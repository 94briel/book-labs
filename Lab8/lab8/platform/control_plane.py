import difflib
import io
import os
import secrets
import sqlite3
import subprocess
import tarfile
from datetime import datetime, timezone
from typing import Annotated, Literal

import docker
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from state import db

ALLOWED = {name.strip() for name in os.environ.get("ALLOWED_SERVICES", "").split(",") if name.strip()}
PROJECT, COMPOSE_FILE = "lab8", "/fleet/docker-compose.yml"
ENVIRONMENTS = ("production", "staging")
RELEASE_IMAGE = "order-fleet"
LEDGER = os.environ.get("LEDGER_PATH", "/data/actions.db")
ACTION_TOKEN = os.environ.get("ACTION_TOKEN", "")

app = FastAPI(title="Remediation control plane")
engine = docker.from_env()


class Action(BaseModel):
    """The whole of what an agent can ask this door to do."""
    action: Literal["rollback"]
    service: str = Field(min_length=1, max_length=40)
    to_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    incident: str = Field(pattern=r"^INC-\d{4}$")


class StagingCopy(BaseModel):
    service: str = Field(min_length=1, max_length=40)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    incident: str = Field(pattern=r"^INC-\d{4}$")


def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
    if not ACTION_TOKEN or not secrets.compare_digest(authorization or "", f"Bearer {ACTION_TOKEN}"):
        raise HTTPException(status_code=401, detail="Acting needs the executor's token")


def require_allowed(service: str) -> None:
    if service not in ALLOWED:
        raise HTTPException(status_code=403, detail=f"{service} is not on the remediation allowlist")


def require_release(version: str) -> None:
    if version not in released_versions():
        raise HTTPException(status_code=422, detail=f"{RELEASE_IMAGE}:{version} is not in the release history")


def require_open_incident(incident: str, service: str) -> None:
    with db() as connection:
        found = connection.execute("SELECT service, status FROM incidents WHERE id = %s", (incident,)).fetchone()
    if found is None or found["status"] != "open" or found["service"] != service:
        raise HTTPException(status_code=409, detail=f"{incident} is not an open incident naming {service}")


def compose(*arguments: str, env: dict[str, str]) -> None:
    try:
        subprocess.run(["docker-compose", "-p", PROJECT, "-f", COMPOSE_FILE, "--profile", "staging", *arguments],
                       env={**os.environ, **env}, check=True, capture_output=True, timeout=180)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        reason = (error.stderr or b"").decode(errors="replace")[-500:]
        raise HTTPException(status_code=502, detail=f"docker compose {arguments[0]} failed: {reason}")


def deployment(environment: str, service: str) -> tuple[str, str]:
    if environment == "production":
        return service, f"{service.upper()}_VERSION"
    return f"{service}-staging", f"STAGING_{service.upper()}_VERSION"


def released_versions() -> dict[str, dict]:
    releases = {}
    for image in engine.images.list(name=RELEASE_IMAGE):
        labels = image.labels or {}
        version = labels.get("org.opencontainers.image.version")
        if version:
            releases[version] = {"image": f"{RELEASE_IMAGE}:{version}", "created": labels.get("org.opencontainers.image.created"),
                                 "notes": labels.get("org.opencontainers.image.description", "")}
    return releases


def ledger() -> sqlite3.Connection:
    connection = sqlite3.connect(LEDGER, isolation_level=None)
    connection.execute("CREATE TABLE IF NOT EXISTS actions (incident TEXT, environment TEXT, action TEXT, service TEXT, "
                       "to_version TEXT, completed_at TEXT, PRIMARY KEY (incident, environment, action))")
    return connection


@app.post("/{environment}/actions", dependencies=[Depends(require_token)])
def act(environment: Literal["production", "staging"], action: Action) -> dict:
    """Validate a constrained action field by field, then carry it out once per incident."""
    require_allowed(action.service)
    require_release(action.to_version)
    require_open_incident(action.incident, action.service)
    key = (action.incident, environment, action.action)
    try:  # the primary key lets exactly one request per incident claim the action, however many retries race
        ledger().execute("INSERT INTO actions VALUES (?, ?, ?, ?, ?, NULL)", (*key, action.service, action.to_version))
    except sqlite3.IntegrityError:
        completed_at = ledger().execute("SELECT completed_at FROM actions WHERE incident = ? AND environment = ? "
                                        "AND action = ?", key).fetchone()[0]
        status = "already-completed" if completed_at else "in-progress"
        print(f"[control-plane] {action.action} for {action.incident} in {environment} is {status}, not repeated", flush=True)
        return {**action.model_dump(), "environment": environment, "status": status, "completed_at": completed_at}
    name, version_variable = deployment(environment, action.service)
    try:
        compose("up", "-d", "--no-deps", "--wait", name, env={version_variable: action.to_version})
    except HTTPException:
        ledger().execute("DELETE FROM actions WHERE incident = ? AND environment = ? AND action = ?", key)
        raise
    completed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ledger().execute("UPDATE actions SET completed_at = ? WHERE incident = ? AND environment = ? AND action = ?",
                     (completed_at, *key))
    print(f"[control-plane] {environment}: {action.service} rolled back to {action.to_version} for {action.incident}", flush=True)
    return {**action.model_dump(), "environment": environment, "status": "completed", "completed_at": completed_at}


@app.post("/staging/copy", dependencies=[Depends(require_token)])
def start_staging_copy(copy: StagingCopy) -> dict:
    require_allowed(copy.service)
    require_release(copy.version)
    require_open_incident(copy.incident, copy.service)
    name, version_variable = deployment("staging", copy.service)
    compose("up", "-d", "--wait", "--force-recreate", name, "traffic-staging", env={version_variable: copy.version})
    print(f"[control-plane] staging: {copy.service} {copy.version} started under replayed traffic for {copy.incident}",
          flush=True)
    return {**copy.model_dump(), "status": "running"}


@app.delete("/staging/copy", dependencies=[Depends(require_token)])
def stop_staging_copy() -> dict:
    compose("stop", "traffic-staging", "payments-staging", "card-network-staging", "rabbitmq-staging", env={})
    print("[control-plane] staging: stopped", flush=True)
    return {"status": "stopped"}


@app.get("/releases")
def releases(service: str) -> dict:
    require_allowed(service)
    deployed = {}
    for environment in ENVIRONMENTS:
        running = engine.containers.list(filters={"label": [f"com.docker.compose.project={PROJECT}",
                                                            f"com.docker.compose.service={deployment(environment, service)[0]}"]})
        deployed[environment] = running[0].attrs["Config"]["Image"].split(":", 1)[1] if running else None
    return {"service": service, "releases": released_versions(), "deployed": deployed}


def source_of(version: str, path: str) -> list[str]:
    container = engine.containers.create(f"{RELEASE_IMAGE}:{version}")
    try:
        stream, _ = container.get_archive(path)
        archive = tarfile.open(fileobj=io.BytesIO(b"".join(stream)))
        file = archive.extractfile(archive.getmembers()[0])
        if file is None:
            raise HTTPException(status_code=404, detail=f"{path} is not a file in {RELEASE_IMAGE}:{version}")
        return file.read().decode().splitlines(keepends=True)
    finally:
        container.remove()


@app.get("/releases/diff")
def diff(service: str, base: str, head: str) -> dict:
    require_allowed(service)
    known = released_versions()
    for version in (base, head):
        if version not in known:
            raise HTTPException(status_code=404, detail=f"{RELEASE_IMAGE}:{version} is not in the release history")
    path = f"/app/services/{service}.py"
    lines = difflib.unified_diff(source_of(base, path), source_of(head, path), f"{base}{path}", f"{head}{path}")
    return {"service": service, "base": base, "head": head, "diff": "".join(lines)}


@app.get("/health")
def health() -> dict:
    return {"status": "healthy", "allowlist": sorted(ALLOWED)}
