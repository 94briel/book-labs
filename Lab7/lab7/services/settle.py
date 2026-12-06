# services/settle.py
"""The nightly settlement, which submits every unsettled payment in one batch.

It uses only the standard library, so the same file runs as a script in the fleet image
and as a Lambda handler in the function image.
"""
import json
import os
import urllib.request
from datetime import datetime, timezone

PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8000")


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(PAYMENTS_URL + path, data, {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def settle(scheduled_at: str) -> dict:
    payments = call("GET", "/payments/unsettled")
    batch = {"batch_id": f"settle-{scheduled_at[:16]}", "payment_ids": [p["id"] for p in payments]}
    result = call("POST", "/settlements", batch)
    print(f"[settle] batch {result['batch_id']}: {result['settled']} payments, {result['amount']:.2f}", flush=True)
    return result


def handler(event: dict, context) -> dict:
    return settle(event["time"])


if __name__ == "__main__":
    settle(datetime.now(timezone.utc).isoformat())
