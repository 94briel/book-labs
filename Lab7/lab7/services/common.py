# services/common.py
"""Plumbing every service in the fleet shares: health, telemetry, metrics, a cache, and a correlation ID."""
import asyncio
import os
import re
import time
import uuid
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

SERVICE = os.environ.get("SERVICE_NAME", "unknown")
STARTED_AT = time.time()
OPERATIONAL_PATHS = ("/health", "/ready", "/telemetry", "/metrics", "/cache", "/simulate", "/docs", "/openapi.json")
CORRELATION_HEADER = "X-Correlation-ID"

REQUESTS = Counter("fleet_requests_total", "Business requests handled", ["service", "method", "status"])
LATENCY = Histogram("fleet_request_seconds", "Business request latency in seconds", ["service"])
CACHE_SIZE = Gauge("fleet_cache_items", "Entries held in the service cache", ["service"])

state = {"degraded": False, "flaky": 0, "slow": 0, "slow_seconds": 0.0}
cache: dict[str, float] = {}
recent_logs: deque[str] = deque(maxlen=8)
recent_requests: deque[tuple[float, int]] = deque(maxlen=200)
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


def log(level: str, message: str) -> None:
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    line = f"{stamp} [{SERVICE}] {level} cid={correlation_id.get()} {message}"
    recent_logs.append(line)
    print(line, flush=True)


def outbound_headers() -> dict[str, str]:
    """The headers every call to another service carries, so the next hop joins the same story."""
    return {CORRELATION_HEADER: correlation_id.get()}


async def check_dependency(name: str) -> None:
    """Fail slowly, the way a timed-out dependency fails, while the service is degraded."""
    if state["degraded"]:
        await asyncio.sleep(0.4)
        raise HTTPException(status_code=503, detail=f"The {name} dependency timed out")


def create_app(title: str, seed_cache: dict[str, float], lifespan=None) -> FastAPI:
    app = FastAPI(title=title, lifespan=lifespan)
    cache.update(seed_cache)
    CACHE_SIZE.labels(SERVICE).set(len(cache))

    @app.middleware("http")
    async def measure(request: Request, call_next):
        incoming = request.headers.get(CORRELATION_HEADER, "")
        correlation_id.set(incoming if re.fullmatch(r"[\w-]{1,64}", incoming) else uuid.uuid4().hex[:8])
        started = time.perf_counter()
        business = not request.url.path.startswith(OPERATIONAL_PATHS)
        if business and state["flaky"] > 0:
            state["flaky"] -= 1
            response = JSONResponse({"detail": "Flaky drill: this request failed"}, status_code=503)
        else:
            response = await call_next(request)
        if business and state["slow"] > 0:
            state["slow"] -= 1
            await asyncio.sleep(state["slow_seconds"])
        response.headers[CORRELATION_HEADER] = correlation_id.get()
        if business:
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

    @app.get("/ready")
    def ready(response: Response) -> dict:
        response.status_code = 503 if state["degraded"] else 200
        return {"service": SERVICE, "ready": not state["degraded"]}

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

    @app.post("/simulate/flaky")
    def flaky(failures: int = 2) -> dict:
        state["flaky"] = failures
        print(f"[{SERVICE}] drill: the next {failures} requests fail with a 503", flush=True)
        return {"service": SERVICE, "flaky": failures}

    @app.post("/simulate/slow")
    def slow(seconds: float = 1.5, count: int = 1) -> dict:
        state.update(slow=count, slow_seconds=seconds)
        print(f"[{SERVICE}] drill: the next {count} responses wait {seconds} s after the work is done", flush=True)
        return {"service": SERVICE, "slow": count, "seconds": seconds}

    @app.post("/simulate/recover")
    def recover() -> dict:
        state.update(degraded=False, flaky=0, slow=0)
        print(f"[{SERVICE}] drill: every drill switched off", flush=True)
        return {"service": SERVICE, "recovered": True}

    @app.post("/simulate/freeze")
    async def freeze() -> dict:
        print(f"[{SERVICE}] drill: the event loop freezes in 0.1 s and stops answering anything", flush=True)
        asyncio.get_running_loop().call_later(0.1, time.sleep, 86_400)
        return {"service": SERVICE, "frozen": True}

    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
