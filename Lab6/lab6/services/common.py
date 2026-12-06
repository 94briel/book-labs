# services/common.py
"""Plumbing every service in the fleet shares: health, telemetry, metrics, and a cache."""
import asyncio
import os
import time
from collections import deque

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

SERVICE = os.environ.get("SERVICE_NAME", "unknown")
STARTED_AT = time.time()
OPERATIONAL_PATHS = ("/health", "/telemetry", "/metrics", "/cache", "/simulate", "/docs", "/openapi.json")

REQUESTS = Counter("fleet_requests_total", "Business requests handled", ["service", "method", "status"])
LATENCY = Histogram("fleet_request_seconds", "Business request latency in seconds", ["service"])
CACHE_SIZE = Gauge("fleet_cache_items", "Entries held in the service cache", ["service"])

state = {"degraded": False}
cache: dict[str, float] = {}
recent_logs: deque[str] = deque(maxlen=8)
recent_requests: deque[tuple[float, int]] = deque(maxlen=200)


def log(level: str, message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {level} {message}"
    recent_logs.append(line)
    print(f"[{SERVICE}] {line}", flush=True)


async def check_dependency(name: str) -> None:
    """Fail slowly, the way a timed-out dependency fails, while the service is degraded."""
    if state["degraded"]:
        await asyncio.sleep(0.4)
        raise HTTPException(status_code=503, detail=f"The {name} dependency timed out")


def create_app(title: str, seed_cache: dict[str, float]) -> FastAPI:
    app = FastAPI(title=title)
    cache.update(seed_cache)
    CACHE_SIZE.labels(SERVICE).set(len(cache))

    @app.middleware("http")
    async def measure(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        if not request.url.path.startswith(OPERATIONAL_PATHS):
            elapsed = time.perf_counter() - started
            REQUESTS.labels(SERVICE, request.method, str(response.status_code)).inc()
            LATENCY.labels(SERVICE).observe(elapsed)
            recent_requests.append((elapsed, response.status_code))
        return response

    @app.get("/health")
    def health() -> dict:
        return {
            "service": SERVICE,
            "status": "degraded" if state["degraded"] else "healthy",
            "uptime_seconds": round(time.time() - STARTED_AT, 1),
        }

    @app.get("/telemetry")
    def telemetry() -> dict:
        durations = sorted(seconds for seconds, _ in recent_requests)
        failures = sum(1 for _, status in recent_requests if status >= 500)
        p95 = durations[int(0.95 * (len(durations) - 1))] if durations else 0.0
        return {
            "service": SERVICE,
            "status": "degraded" if state["degraded"] else "healthy",
            "error_rate": round(failures / len(recent_requests), 3) if recent_requests else 0.0,
            "latency_p95_ms": round(p95 * 1000, 1),
            "requests_observed": len(recent_requests),
            "cache_items": len(cache),
            "recent_logs": list(recent_logs),
        }

    @app.post("/cache/flush")
    def flush_cache() -> dict:
        dropped = len(cache)
        cache.clear()
        CACHE_SIZE.labels(SERVICE).set(0)
        log("INFO", f"cache flushed, {dropped} entries dropped")
        return {"service": SERVICE, "flushed": dropped}

    @app.post("/simulate/degrade")
    def degrade() -> dict:
        state["degraded"] = True
        print(f"[{SERVICE}] drill: degraded mode switched on", flush=True)
        return {"service": SERVICE, "degraded": True}

    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
