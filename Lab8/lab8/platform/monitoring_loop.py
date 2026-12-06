import os
from datetime import datetime
from typing import Literal

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, Field

from metrics import PROMETHEUS_URL
from state import audit, db, kill_switch_engaged

CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://control-plane:8088")
RUN_BUDGET = 40
MAX_RUNS_PER_HOUR = 3

app = FastAPI(title="Monitoring loop")


class AlertLabels(BaseModel):
    alertname: Literal["CaptureErrorRateHigh"]
    service: Literal["orders", "payments"]


class Alert(BaseModel):
    """The only fields a run receives; annotations and every other label are never read."""
    status: Literal["firing", "resolved"]
    labels: AlertLabels
    startsAt: datetime
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16}$")


class Notification(BaseModel):
    alerts: list[Alert] = Field(max_length=20)


@app.post("/alerts")
def receive(notification: Notification) -> dict:
    opened = [open_incident(alert) for alert in notification.alerts if alert.status == "firing"]
    return {"incidents": [incident for incident in opened if incident]}


def still_firing(alert: Alert) -> bool:
    query = f'ALERTS{{alertname="{alert.labels.alertname}", service="{alert.labels.service}", alertstate="firing"}}'
    return bool(httpx.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": query}, timeout=10).json()["data"]["result"])


def open_incident(alert: Alert) -> str | None:
    key = f"{alert.fingerprint}/{alert.startsAt.isoformat()}"  # the alert's own identity, which every repeat shares
    with db() as connection:
        repeat = connection.execute("UPDATE incidents SET notifications = notifications + 1 WHERE alert_key = %s "
                                    "RETURNING id, notifications", (key,)).fetchone()
        if repeat:
            audit(repeat["id"], "monitoring-loop", "invoke_workflow", "repeat attached", notification=repeat["notifications"])
            print(f"[monitoring-loop] notification {repeat['notifications']} of {key} attached to {repeat['id']}", flush=True)
            return repeat["id"]
        if not still_firing(alert):
            print(f"[monitoring-loop] notification of {key} dropped: Prometheus no longer fires that alert", flush=True)
            return None
        release = httpx.get(f"{CONTROL_PLANE_URL}/releases", params={"service": alert.labels.service},
                            timeout=10).json()["deployed"]["production"]
        incident = connection.execute("INSERT INTO incidents (alert_key, service, release) VALUES (%s, %s, %s) "
                                      "RETURNING id", (key, alert.labels.service, release)).fetchone()["id"]
        started = connection.execute("SELECT count(*) AS n FROM runs JOIN incidents ON id = incident "
                                     "WHERE opened_at > now() - interval '1 hour'").fetchone()["n"]
        if kill_switch_engaged() or started >= MAX_RUNS_PER_HOUR:
            connection.execute("UPDATE incidents SET status = 'paged' WHERE id = %s", (incident,))
            audit(incident, "monitoring-loop", "invoke_workflow", "paged a person", runs_this_hour=started)
            print(f"[monitoring-loop] {incident} opened, no run started: paging a person", flush=True)
            return incident
        connection.execute("INSERT INTO runs (incident, step, budget) VALUES (%s, 'discover', %s)", (incident, RUN_BUDGET))
    audit(incident, "monitoring-loop", "invoke_workflow", "run started", alert=key, release=release, budget=RUN_BUDGET)
    print(f"[monitoring-loop] {incident} opened for {alert.labels.service} {release}, alert {key}, "
          f"run started with a budget of {RUN_BUDGET} model calls", flush=True)
    return incident
