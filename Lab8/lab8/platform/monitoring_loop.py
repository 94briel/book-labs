import os
from datetime import datetime
from typing import Literal

import httpx
from fastapi import BackgroundTasks, FastAPI
from pydantic import BaseModel, Field

from lead_agent import respond
from state import audit, db, kill_switch_engaged

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")

app = FastAPI(title="Monitoring loop")


class AlertLabels(BaseModel):
    alertname: Literal["CaptureErrorRateHigh"]
    service: Literal["orders", "payments"]


class Alert(BaseModel):
    status: Literal["firing", "resolved"]
    labels: AlertLabels
    startsAt: datetime
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16}$")


class Notification(BaseModel):
    alerts: list[Alert] = Field(max_length=20)


@app.post("/alerts")
def receive(notification: Notification, runs: BackgroundTasks) -> dict:
    opened = [open_incident(alert) for alert in notification.alerts if alert.status == "firing"]
    for incident in opened:
        if incident and incident["status"] == "open":
            runs.add_task(respond, incident)
    return {"incidents": [incident["id"] for incident in opened if incident]}


def still_firing(alert: Alert) -> bool:
    query = f'ALERTS{{alertname="{alert.labels.alertname}", service="{alert.labels.service}", alertstate="firing"}}'
    return bool(httpx.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": query}, timeout=10).json()["data"]["result"])


def open_incident(alert: Alert) -> dict | None:
    key = f"{alert.fingerprint}/{alert.startsAt.isoformat()}"
    if not still_firing(alert):
        print(f"[monitoring-loop] notification of {key} dropped: Prometheus no longer fires that alert", flush=True)
        return None
    status = "paged" if kill_switch_engaged() else "open"
    with db() as connection:
        incident = connection.execute("INSERT INTO incidents (alert_key, service, status) VALUES (%s, %s, %s) "
                                      "ON CONFLICT (alert_key) DO NOTHING RETURNING *",
                                      (key, alert.labels.service, status)).fetchone()
    if incident is None:
        print(f"[monitoring-loop] notification of {key} repeated: its incident is already open", flush=True)
        return None
    audit(incident["id"], "monitoring-loop", "invoke_workflow", "incident opened", alert=key, status=status)
    print(f"[monitoring-loop] {incident['id']} opened for {alert.labels.service}, alert {key}: "
          f"{'paging a person, the kill switch is engaged' if status == 'paged' else 'lead agent started'}", flush=True)
    return incident
