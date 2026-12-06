import asyncio
import time
from collections import deque

from fastapi import FastAPI

BASE_SECONDS = 0.10
SECONDS_PER_RECENT_CHARGE = 0.08

app = FastAPI(title="Card network (simulated)")
recent: deque[float] = deque()


@app.post("/authorizations")
async def authorize(charge: dict) -> dict:
    now = time.monotonic()
    recent.append(now)
    while recent[0] < now - 1:
        recent.popleft()
    await asyncio.sleep(BASE_SECONDS + SECONDS_PER_RECENT_CHARGE * len(recent))
    return {"approved": True, "order_id": charge.get("order_id")}


@app.get("/health")
def health() -> dict:
    return {"service": "card-network", "status": "healthy", "authorizations_last_second": len(recent)}
