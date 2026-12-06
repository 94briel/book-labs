# control_plane.py
"""The only component that holds the Docker socket, and the narrow door in front of it."""
import os

import docker
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

PROJECT = os.environ.get("COMPOSE_PROJECT", "incident-fleet")
ALLOWED = {name.strip() for name in os.environ.get("ALLOWED_SERVICES", "").split(",") if name.strip()}

app = FastAPI(title="Remediation control plane")
engine = docker.from_env()


class Target(BaseModel):
    service: str = Field(min_length=1, max_length=40)


def require_allowed(service: str) -> None:
    if service not in ALLOWED:
        raise HTTPException(status_code=403, detail=f"{service} is not on the remediation allowlist")


def find_container(service: str):
    matches = engine.containers.list(filters={"label": [
        f"com.docker.compose.project={PROJECT}",
        f"com.docker.compose.service={service}",
    ]})
    if len(matches) != 1:
        raise HTTPException(status_code=409, detail=f"Expected one running {service} container, found {len(matches)}")
    return matches[0]


@app.post("/restart")
def restart(target: Target) -> dict:
    require_allowed(target.service)
    container = find_container(target.service)
    container.restart(timeout=5)
    print(f"[control-plane] restarted {target.service} ({container.name})", flush=True)
    return {"service": target.service, "action": "restart", "status": "completed"}


@app.post("/flush-cache")
def flush_cache(target: Target) -> dict:
    require_allowed(target.service)
    response = httpx.post(f"http://{target.service}:8000/cache/flush", timeout=5)
    response.raise_for_status()
    print(f"[control-plane] flushed the {target.service} cache", flush=True)
    return {"service": target.service, "action": "flush_cache", "status": "completed"}


@app.get("/health")
def health() -> dict:
    return {"status": "healthy", "allowlist": sorted(ALLOWED)}
