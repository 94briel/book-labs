import json
import os
import time
from pathlib import Path

import httpx

from metrics import ERROR_RATE_FLOOR, capture_error_rate
from state import audit, db, kill_switch_engaged

CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://control-plane:8088")
TOKEN = {"Authorization": f"Bearer {os.environ['ACTION_TOKEN']}"}
CONTRACT = json.loads(Path(__file__).with_name("contracts").joinpath("orders-payments.json").read_text())
TYPES = {"integer": int, "string": str}


class Stopped(Exception):
    pass


def wait(seconds: float) -> None:
    time.sleep(seconds)
    if kill_switch_engaged():
        raise Stopped("the kill switch was engaged during the check")


def control_plane(method: str, path: str, body: dict | None = None) -> dict:
    response = httpx.request(method, f"{CONTROL_PLANE_URL}{path}", json=body, headers=TOKEN, timeout=240)
    response.raise_for_status()
    return response.json()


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


def staging_check(incident: str, action: dict) -> dict:
    with db() as connection:
        release = connection.execute("SELECT release FROM incidents WHERE id = %s", (incident,)).fetchone()["release"]
    service = action["service"]
    control_plane("POST", "/staging/copy", {"service": service, "version": release, "incident": incident})
    try:
        wait(45)
        before = capture_error_rate("staging", f"{service}-staging")
        control_plane("POST", "/staging/actions", action)
        wait(75)
        after = capture_error_rate("staging", f"{service}-staging")
        contract = verify_contract(f"http://{service}-staging:8000")
    finally:
        control_plane("DELETE", "/staging/copy")
    return {"release": release, "error_rate_on_release": before, "error_rate_after_action": after,
            "reproduced": before is not None and before > ERROR_RATE_FLOOR,
            "cleared": after is not None and after < ERROR_RATE_FLOOR, "contract": contract}


def carry_out(row: dict) -> None:
    incident, environment, action = row["incident"], row["environment"], row["action"]
    with db() as connection:
        connection.execute("UPDATE actions SET status = 'running' WHERE incident = %s AND environment = %s",
                           (incident, environment))
    print(f"[executor] {environment} {json.dumps(action)}", flush=True)
    try:
        if environment == "staging":
            result = staging_check(incident, action)
        else:
            result = control_plane("POST", "/production/actions", action)
            if result["status"] == "in-progress":
                return
        status = "done"
    except (httpx.HTTPError, Stopped) as error:
        detail = error.response.text if isinstance(error, httpx.HTTPStatusError) else f"{type(error).__name__}: {error}"
        result, status = {"error": detail[:500]}, "failed"
    with db() as connection:
        connection.execute("UPDATE actions SET status = %s, result = %s WHERE incident = %s AND environment = %s",
                           (status, json.dumps(result), incident, environment))
    audit(incident, "executor", "execute_tool", f"{environment} {action['action']}", status=status, result=result)
    print(f"[executor] {environment} {status}: {json.dumps(result)}", flush=True)


def main() -> None:
    with db() as connection:
        connection.execute("UPDATE actions SET status = 'failed', result = %s WHERE environment = 'staging' "
                           "AND status = 'running'", (json.dumps({"error": "the executor restarted during the check"}),))
    while True:
        time.sleep(2)
        if kill_switch_engaged():
            continue
        with db() as connection:
            row = connection.execute(
                "SELECT * FROM actions WHERE (environment = 'staging' AND status = 'requested') "
                "OR (environment = 'production' AND status IN ('approved', 'running')) LIMIT 1").fetchone()
        if row:
            carry_out(row)


if __name__ == "__main__":
    main()
