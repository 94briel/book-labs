# burst.py
"""Bursts of requests: python burst.py orders 20, or python burst.py get http://payments:8000/payments 6"""
import asyncio
import os
import sys
from collections import Counter

import httpx

ORDERS_URL = os.environ.get("ORDERS_URL", "http://orders:8000")


async def orders(count: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        responses = await asyncio.gather(*(
            client.post(f"{ORDERS_URL}/orders/async", json={"item": "chromecast", "quantity": 1})
            for _ in range(int(count))
        ))
    print(f"[burst] {count} orders sent, statuses {dict(Counter(r.status_code for r in responses))}", flush=True)


async def get(url: str, count: str) -> None:
    for _ in range(int(count)):
        async with httpx.AsyncClient(timeout=10) as client:  # a new client per request opens a new connection
            response = await client.get(url)
        print(f"[burst] {response.status_code} {response.text}", flush=True)


if __name__ == "__main__":
    asyncio.run({"orders": orders, "get": get}[sys.argv[1]](*sys.argv[2:]))
