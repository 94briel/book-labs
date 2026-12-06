# services/orders.py
"""The orders service, which runs every order as a saga across inventory, payments, and shipping."""
import os
import uuid
from contextlib import asynccontextmanager
from itertools import count
from typing import Literal

import httpx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from services import bus
from services.common import create_app, log, outbound_headers
from services.resilience import CircuitBreaker, call_with_retry


@asynccontextmanager
async def lifespan(app):
    await bus.connect()
    await bus.subscribe("orders", ["shipping.scheduled", "payment.failed", "inventory.rejected"], on_event)
    yield
    await bus.close()


app = create_app("Orders service", seed_cache={}, lifespan=lifespan)

INVENTORY_URL = os.environ.get("INVENTORY_URL", "http://inventory:8000")
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8000")
SHIPPING_URL = os.environ.get("SHIPPING_URL", "http://shipping:8000")
PRICES = {"tv": 499, "phone": 299, "chromecast": 39}
BREAKERS = {httpx.URL(url).host: CircuitBreaker(httpx.URL(url).host)
            for url in (INVENTORY_URL, PAYMENTS_URL, SHIPPING_URL)}

orders: dict[int, dict] = {}
order_ids = count(1001)


class OrderIn(BaseModel):
    item: Literal["tv", "phone", "chromecast"]
    quantity: int = Field(ge=1, le=10)


def new_order(order: OrderIn) -> dict:
    record = {"id": next(order_ids), **order.model_dump(), "amount": PRICES[order.item] * order.quantity,
              "status": "PENDING", "charge_key": uuid.uuid4().hex}
    orders[record["id"]] = record
    log("INFO", f"order {record['id']} placed, {order.quantity} x {order.item}, {record['amount']:.2f}")
    return record


async def call(client: httpx.AsyncClient, method: str, url: str, headers: dict | None = None, **kwargs) -> dict:
    async def attempt() -> dict:
        response = await client.request(method, url, headers={**outbound_headers(), **(headers or {})}, **kwargs)
        response.raise_for_status()
        return response.json()

    breaker = BREAKERS[httpx.URL(url).host]
    return await call_with_retry(lambda: breaker.call(attempt), f"{method} {url}")


async def run_saga(order: dict) -> int:
    """Reserve, charge, and ship in order; on failure, undo the completed steps in reverse."""
    line = {"order_id": order["id"], "item": order["item"], "quantity": order["quantity"]}
    completed: list[str] = []
    step = "inventory"
    async with httpx.AsyncClient(timeout=1) as client:
        try:
            await call(client, "POST", f"{INVENTORY_URL}/reservations", json=line)
            completed.append("inventory")
            step = "payment"
            payment = await call(client, "POST", f"{PAYMENTS_URL}/payments",
                                 json={"order_id": order["id"], "amount": order["amount"]},
                                 headers={"Idempotency-Key": order["charge_key"]})
            order["payment_id"] = payment["id"]
            completed.append("payment")
            step = "shipping"
            await call(client, "POST", f"{SHIPPING_URL}/shipments", json=line)
        except httpx.HTTPError as error:
            failure = error.response if isinstance(error, httpx.HTTPStatusError) else None
            reason = type(error).__name__
            if failure is not None:
                try:
                    reason = failure.json()["detail"]
                except ValueError:
                    reason = failure.text
            order.update(status="CANCELLED", failed_step=step, reason=reason, compensated=[])
            log("WARN", f"order {order['id']} failed at {step}: {reason}")
            if "payment" in completed:
                await call(client, "POST", f"{PAYMENTS_URL}/refunds", json={"payment_id": order["payment_id"]})
                order["compensated"].append("payment")
                log("INFO", f"order {order['id']} compensated payment, refunded payment {order['payment_id']}")
            if "inventory" in completed:
                await call(client, "DELETE", f"{INVENTORY_URL}/reservations/{order['id']}")
                order["compensated"].append("inventory")
                log("INFO", f"order {order['id']} compensated inventory, reservation released")
            return failure.status_code if failure is not None else 503
    order["status"] = "CONFIRMED"
    log("INFO", f"order {order['id']} confirmed")
    return 201


@app.get("/orders")
async def list_orders() -> list[dict]:
    return list(orders.values())[-20:]


@app.get("/orders/{order_id}")
async def get_order(order_id: int) -> dict:
    if order_id not in orders:
        raise HTTPException(status_code=404, detail=f"No order {order_id}")
    return orders[order_id]


@app.post("/orders", status_code=201)
async def place_order(order: OrderIn) -> JSONResponse:
    record = new_order(order)
    status = await run_saga(record)
    return JSONResponse(record, status_code=status)


@app.post("/orders/async", status_code=202)
async def place_order_async(order: OrderIn) -> JSONResponse:
    record = new_order(order)
    try:
        await bus.publish("order.placed", {"order_id": record["id"], "item": record["item"], "quantity": record["quantity"],
                                           "amount": record["amount"], "charge_key": record["charge_key"]})
    except Exception as error:
        record.update(status="CANCELLED", failed_step="publish", reason=type(error).__name__)
        log("WARN", f"order {record['id']} cancelled, order.placed was not published: {record['reason']}")
        return JSONResponse(record, status_code=503)
    return JSONResponse(record, status_code=202, headers={"Location": f"/orders/{record['id']}"})


async def on_event(routing_key: str, event: dict) -> None:
    order = orders.get(event["order_id"])
    if order is None:
        log("WARN", f"{routing_key} for unknown order {event['order_id']}, ignored")
        return
    if routing_key == "shipping.scheduled":
        order["status"] = "CONFIRMED"
    else:
        order.update(status="CANCELLED", failed_step=routing_key.split(".")[0], reason=event["reason"])
    log("INFO", f"order {order['id']} {order['status'].lower()} after {routing_key}")
