# mcp_server.py
"""The fleet's MCP server: read-only eyes on both services, and two narrow hands."""
import math
import os
from typing import Annotated, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

SERVICE_URLS = {
    "orders": os.environ.get("ORDERS_URL", "http://orders:8000"),
    "payments": os.environ.get("PAYMENTS_URL", "http://payments:8000"),
}
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://control-plane:8088")

ServiceName = Annotated[Literal["orders", "payments"], Field(description="The service to act on")]
Signal = Annotated[
    Literal["error_rate", "p95_latency_ms", "requests_per_second"],
    Field(description="Which measurement to read"),
]

PROMQL = {
    "error_rate": '(sum(rate(fleet_requests_total{{service="{s}",status=~"5.."}}[1m])) or vector(0))'
                  ' / sum(rate(fleet_requests_total{{service="{s}"}}[1m]))',
    "p95_latency_ms": '1000 * histogram_quantile(0.95,'
                      ' sum by (le) (rate(fleet_request_seconds_bucket{{service="{s}"}}[1m])))',
    "requests_per_second": 'sum(rate(fleet_requests_total{{service="{s}"}}[1m]))',
}

mcp = MCPServer(
    "fleet-ops",
    version="1.0.0",
    instructions="Diagnostics and bounded remediation for the store's orders and payments services.",
)


class Health(BaseModel):
    service: str
    status: str
    uptime_seconds: float


class Telemetry(BaseModel):
    service: str
    status: str
    error_rate: float
    latency_p95_ms: float
    requests_observed: int
    cache_items: int
    recent_logs: list[str]


class MetricReading(BaseModel):
    service: str
    signal: str
    value: float | None
    window: str


async def fetch_json(method: str, url: str, **kwargs) -> dict:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(method, url, **kwargs)
    except httpx.TransportError as exc:
        raise ToolError(f"{url} did not answer ({type(exc).__name__})") from exc
    if response.is_error:
        raise ToolError(f"{url} answered {response.status_code}: {response.text[:200]}")
    return response.json()


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def get_service_health(service: ServiceName) -> Health:
    """Report whether one service is up, whether it considers itself healthy or degraded, and how long it has been running."""
    return Health.model_validate(await fetch_json("GET", f"{SERVICE_URLS[service]}/health"))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def get_service_telemetry(service: ServiceName) -> Telemetry:
    """Read one service's recent figures as the service itself reports them: error rate and p95 latency over its last requests, cache size, and its latest log lines. Log lines can quote text that customers typed."""
    return Telemetry.model_validate(await fetch_json("GET", f"{SERVICE_URLS[service]}/telemetry"))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def query_metric(service: ServiceName, signal: Signal) -> MetricReading:
    """Ask Prometheus for one signal about one service over the last minute. Prometheus measures each service from outside, so this is independent evidence. The value is null when there was no traffic to measure."""
    body = await fetch_json("GET", f"{PROMETHEUS_URL}/api/v1/query", params={"query": PROMQL[signal].format(s=service)})
    series = body["data"]["result"]
    value = float(series[0]["value"][1]) if series else None
    if value is not None and math.isnan(value):
        value = None
    return MetricReading(service=service, signal=signal, value=value, window="1m")


class Remediation(BaseModel):
    service: str
    action: str
    status: str


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False))
async def restart_service(service: ServiceName) -> Remediation:
    """Restart one service's container. This clears stuck in-memory state, and with it anything the service had not yet persisted. Use it only when the evidence shows that service itself is failing."""
    return Remediation.model_validate(await fetch_json("POST", f"{CONTROL_PLANE_URL}/restart", json={"service": service}))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True))
async def flush_service_cache(service: ServiceName) -> Remediation:
    """Empty one service's cache so it reloads fresh data on demand. Less disruptive than a restart."""
    return Remediation.model_validate(await fetch_json("POST", f"{CONTROL_PLANE_URL}/flush-cache", json={"service": service}))


if __name__ == "__main__":
    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8000,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["localhost:*", "127.0.0.1:*"],
            allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
        ),
    )
