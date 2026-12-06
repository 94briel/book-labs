import asyncio
import os
import random

import httpx

ORDERS_URL = os.environ.get("ORDERS_URL", "http://orders:8000")
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8000")
TERMINALS = 4


async def terminal(number: int, client: httpx.AsyncClient) -> None:
    charges = random.Random(number)
    while True:
        payment = {"order_id": charges.randint(1001, 1999), "amount": round(charges.uniform(5, 300), 2)}
        requests: list[tuple[str, str, dict | None]] = [("POST", f"{PAYMENTS_URL}/payments", payment)]
        if ORDERS_URL:
            requests.insert(0, ("GET", f"{ORDERS_URL}/orders", None))
        for method, url, body in requests:
            try:
                await client.request(method, url, json=body)
            except httpx.HTTPError:
                pass
        await asyncio.sleep(1)


async def main() -> None:
    async with httpx.AsyncClient(timeout=3) as client:
        await asyncio.gather(*(terminal(number, client) for number in range(TERMINALS)))


if __name__ == "__main__":
    asyncio.run(main())
