# services/label_worker.py
"""The label printer, which takes jobs from the shipping.labels work queue one at a time."""
import asyncio
import hashlib
import os

import httpx

from services import bus
from services.common import log, outbound_headers

SHIPPING_URL = os.environ.get("SHIPPING_URL", "http://shipping:8000")
CRASH_AFTER_PRINT = os.environ.get("CRASH_AFTER_PRINT") == "1"


def render(job: dict) -> str:
    """A stand-in for rendering a label image: a fraction of a second of pure CPU work."""
    digest = str(job["order_id"]).encode()
    for _ in range(1_000_000):
        digest = hashlib.sha256(digest).digest()
    return f"LBL-{job['order_id']}-{digest.hex()[:8]}"


async def print_label(routing_key: str, job: dict) -> None:
    label = render(job)
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.put(f"{SHIPPING_URL}/shipments/{job['order_id']}/label", json={"label": label},
                                    headers=outbound_headers())
    if response.status_code == 404:
        log("WARN", f"order {job['order_id']} has no shipment any more, label {label} dropped")
        return
    response.raise_for_status()
    log("INFO", f"order {job['order_id']} label {label} printed")
    if CRASH_AFTER_PRINT:
        log("WARN", "drill: crashing before the acknowledgment")
        os._exit(1)


async def main() -> None:
    await bus.connect()
    await bus.subscribe("shipping.labels", [], print_label)
    await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
