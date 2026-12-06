import os

import httpx

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
ERROR_RATE_FLOOR = 0.05


def capture_error_rate(job: str = "fleet", service: str = "payments") -> float | None:
    selector = f'job="{job}", service="{service}", method="POST"'
    query = (f'(sum(rate(fleet_requests_total{{{selector}, status=~"5.."}}[1m])) or vector(0))'
             f' / sum(rate(fleet_requests_total{{{selector}}}[1m]))')
    result = httpx.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": query}, timeout=10).json()["data"]["result"]
    return round(float(result[0]["value"][1]), 3) if result else None
