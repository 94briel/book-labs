import difflib
import json
import math
import os
import subprocess
import time
from pathlib import Path
from threading import Lock
from typing import Literal

import docker
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from state import audit, db, kill_switch_engaged

ALLOWED = {"payments"}
PROJECT, COMPOSE_FILE = "lab8", "/fleet/docker-compose.yml"
RELEASE_IMAGE = "order-fleet"
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
ERROR_RATE_FLOOR = 0.05
CONTRACT = json.loads(Path(__file__).with_name("contracts").joinpath("orders-payments.json").read_text())
TYPES = {"integer": int, "string": str}

app = FastAPI(title="Remediation control plane")
engine = docker.from_env()


class Action(BaseModel):
    action: Literal["rollback"]
    service: str = Field(min_length=1, max_length=40)
    to_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    incident: str = Field(pattern=r"^INC-\d{4}$")


def released_versions() -> dict[str, dict]:
    releases = {}
    for image in engine.images.list(name=RELEASE_IMAGE):
        labels = image.labels or {}
        version = labels.get("org.opencontainers.image.version")
        if version:
            releases[version] = {"created": labels.get("org.opencontainers.image.created"),
                                 "notes": labels.get("org.opencontainers.image.description", "")}
    return releases


def running_version(service: str) -> str | None:
    running = engine.containers.list(filters={"label": [f"com.docker.compose.project={PROJECT}",
                                                        f"com.docker.compose.service={service}"]})
    return running[0].attrs["Config"]["Image"].split(":", 1)[1] if running else None


def checked(incident: str, status: str) -> Action:
    with db() as connection:
        row = connection.execute("SELECT a.action, a.status, a.staging, i.status AS incident_status FROM actions a "
                                 "JOIN incidents i ON i.id = a.incident WHERE a.incident = %s", (incident,)).fetchone()
    if row is None or row["status"] != status:
        raise HTTPException(status_code=409, detail=f"{incident} has no action in status {status}")
    if status == "approved" and not (row["staging"] or {}).get("passed"):
        raise HTTPException(status_code=409, detail=f"{incident} has no passing staging check")
    action = Action.model_validate(row["action"])
    if kill_switch_engaged():
        raise HTTPException(status_code=423, detail="the kill switch is engaged")
    if action.service not in ALLOWED:
        raise HTTPException(status_code=403, detail=f"{action.service} is not on the remediation allowlist")
    if action.to_version not in released_versions():
        raise HTTPException(status_code=422, detail=f"{action.to_version} is not in the release history")
    if status == "approved" and running_version(action.service) not in (None, row["staging"]["release"]):
        raise HTTPException(status_code=409, detail=f"{action.service} no longer runs the release staging tested")
    if row["incident_status"] != "open" or action.incident != incident:
        raise HTTPException(status_code=409, detail=f"{incident} is not an open incident")
    return action


def compose(*arguments: str, env: dict[str, str]) -> None:
    try:
        subprocess.run(["docker-compose", "-p", PROJECT, "-f", COMPOSE_FILE, "--profile", "staging", *arguments],
                       env={**os.environ, **env}, check=True, capture_output=True, timeout=180)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        reason = (error.stderr or b"").decode(errors="replace")[-500:]
        raise HTTPException(status_code=502, detail=f"docker compose {arguments[0]} failed: {reason}")


def wait(seconds: float) -> None:
    time.sleep(seconds)
    if kill_switch_engaged():
        raise HTTPException(status_code=423, detail="the kill switch was engaged")


def capture_error_rate(job: str, service: str) -> float | None:
    selector = f'job="{job}", service="{service}", method="POST"'
    query = (f'(sum(rate(fleet_requests_total{{{selector}, status=~"5.."}}[1m])) or vector(0))'
             f' / sum(rate(fleet_requests_total{{{selector}}}[1m]))')
    result = httpx.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": query}, timeout=10).json()["data"]["result"]
    rate = float(result[0]["value"][1]) if result else math.nan
    return None if math.isnan(rate) else round(rate, 3)


def verify_contract(base_url: str) -> dict:
    failures, read = [], {}
    for interaction in CONTRACT["interactions"]:
        request, expected = interaction["request"], interaction["response"]
        body = {key: read[value[1:-1]] if str(value).startswith("{") else value for key, value in request["body"].items()}
        answer = httpx.request(request["method"], base_url + request["path"], json=body,
                               headers=request.get("headers"), timeout=10)
        fields = answer.json() if answer.content else {}
        if answer.status_code != expected["status"]:
            failures.append(f"{interaction['description']}: status {answer.status_code}, expected {expected['status']}")
        for field, kind in expected["reads"].items():
            if not isinstance(fields.get(field), TYPES[kind]):
                failures.append(f"{interaction['description']}: field {field} is not a {kind}")
            read[field] = fields.get(field)
    return {"consumer": CONTRACT["consumer"], "provider": CONTRACT["provider"], "passed": not failures,
            "interactions": len(CONTRACT["interactions"]), "failures": failures}


staging_copy = Lock()


@app.post("/actions/{incident}/staging")
def stage(incident: str) -> dict:
    with staging_copy:
        action = checked(incident, "proposed")
        release = running_version(action.service)
        copy, variable = f"{action.service}-staging", f"STAGING_{action.service.upper()}_VERSION"
        print(f"[control-plane] staging: {action.service} {release} under replayed traffic for {incident}", flush=True)
        try:
            compose("up", "-d", "--wait", "--force-recreate", copy, "traffic-staging", env={variable: release})
            wait(45)
            before = capture_error_rate("staging", copy)
            compose("up", "-d", "--no-deps", "--wait", copy, env={variable: action.to_version})
            wait(75)
            after = capture_error_rate("staging", copy)
            contract = verify_contract(f"http://{copy}:8000")
        finally:
            compose("stop", "traffic-staging", copy, "card-network-staging", "rabbitmq-staging", env={})
    reproduced = before is not None and before > ERROR_RATE_FLOOR
    cleared = after is not None and after < ERROR_RATE_FLOOR
    staging = {"release": release, "error_rate_on_release": before, "error_rate_after_action": after,
               "contract": contract, "passed": reproduced and cleared and contract["passed"]}
    with db() as connection:
        connection.execute("UPDATE actions SET staging = %s, status = %s WHERE incident = %s",
                           (json.dumps(staging), "pending-approval" if staging["passed"] else "rejected-in-staging",
                            incident))
    audit(incident, "control-plane", "execute_tool", "staging check", **staging)
    print(f"[control-plane] staging for {incident}: {json.dumps(staging)}", flush=True)
    return staging


@app.post("/actions/{incident}/execute")
def execute(incident: str) -> dict:
    action = checked(incident, "approved")
    with db() as connection:
        claimed = connection.execute("UPDATE actions SET status = 'running' WHERE incident = %s AND status = 'approved' "
                                     "RETURNING incident", (incident,)).fetchone()
    if claimed is None:
        raise HTTPException(status_code=409, detail=f"the action for {incident} is already running or done")
    samples = []
    try:
        compose("up", "-d", "--no-deps", "--wait", action.service,
                env={f"{action.service.upper()}_VERSION": action.to_version})
        print(f"[control-plane] production: {action.service} rolled back to {action.to_version} for {incident}",
              flush=True)
        for _ in range(8):
            wait(15)
            samples.append(capture_error_rate("fleet", action.service))
            print(f"[control-plane] VERIFY {incident} capture error rate {samples[-1]}", flush=True)
        last_minute = samples[-4:]
        verdict = "PASS" if all(rate is not None and rate < ERROR_RATE_FLOOR for rate in last_minute) else "FAIL"
    except Exception as error:
        verdict, samples = "FAIL", samples + [getattr(error, "detail", repr(error))]
    result = {**action.model_dump(), "verdict": verdict, "samples": samples}
    with db() as connection:
        connection.execute("UPDATE actions SET status = 'done', result = %s WHERE incident = %s",
                           (json.dumps(result), incident))
        connection.execute("UPDATE incidents SET status = %s WHERE id = %s",
                           ("resolved" if verdict == "PASS" else "escalated", incident))
    audit(incident, "control-plane", "execute_tool", f"rollback {verdict}", **result)
    print(f"[control-plane] {verdict} for {incident}: {json.dumps(result)}", flush=True)
    return result


@app.get("/releases")
def releases(service: str) -> dict:
    return {"service": service, "releases": released_versions(), "running": running_version(service)}


@app.get("/releases/diff")
def diff(service: str, base: str, head: str) -> dict:
    known = released_versions()
    if service not in ALLOWED or base not in known or head not in known:
        raise HTTPException(status_code=404, detail=f"no releases {base} and {head} of {service}")
    path = f"/app/services/{service}.py"
    base_lines, head_lines = (engine.containers.run(f"{RELEASE_IMAGE}:{version}", ["cat", path], remove=True)
                              .decode().splitlines(keepends=True) for version in (base, head))
    return {"service": service, "base": base, "head": head,
            "diff": "".join(difflib.unified_diff(base_lines, head_lines, f"{base}{path}", f"{head}{path}"))}
