import math
import os
from typing import Annotated, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from state import kill_switch_engaged

SERVICE_URLS = {
    "orders": os.environ.get("ORDERS_URL", "http://orders:8000"),
    "payments": os.environ.get("PAYMENTS_URL", "http://payments:8000"),
}
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://control-plane:8088")

ServiceName = Annotated[Literal["orders", "payments"], Field(description="The service to inspect")]
Version = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$", description="A release version, such as 2.0.0")]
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
    version="2.0.0",
    instructions="Read-only diagnostics for the store's orders and payments services and their releases.",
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


class ReleaseHistory(BaseModel):
    service: str
    releases: dict[str, dict]
    deployed: dict[str, str | None]


class ReleaseDiff(BaseModel):
    service: str
    base: str
    head: str
    diff: str


async def fetch_json(method: str, url: str, **kwargs) -> dict:
    if kill_switch_engaged():
        raise ToolError("The kill switch is engaged: every tool call is refused until a person releases it")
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
    return Health.model_validate(await fetch_json("GET", f"{SERVICE_URLS[service]}/health"))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def get_service_telemetry(service: ServiceName) -> Telemetry:
    return Telemetry.model_validate(await fetch_json("GET", f"{SERVICE_URLS[service]}/telemetry"))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def query_metric(service: ServiceName, signal: Signal) -> MetricReading:
    body = await fetch_json("GET", f"{PROMETHEUS_URL}/api/v1/query", params={"query": PROMQL[signal].format(s=service)})
    series = body["data"]["result"]
    value = float(series[0]["value"][1]) if series else None
    if value is not None and math.isnan(value):
        value = None
    return MetricReading(service=service, signal=signal, value=value, window="1m")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def get_release_history(service: ServiceName) -> ReleaseHistory:
    return ReleaseHistory.model_validate(await fetch_json("GET", f"{CONTROL_PLANE_URL}/releases", params={"service": service}))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def get_release_diff(service: ServiceName, base: Version, head: Version) -> ReleaseDiff:
    url = f"{CONTROL_PLANE_URL}/releases/diff"
    return ReleaseDiff.model_validate(await fetch_json("GET", url, params={"service": service, "base": base, "head": head}))


if __name__ == "__main__":
    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8000,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["localhost:*", "127.0.0.1:*", "mcp-server:*"],
            allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
        ),
    )
