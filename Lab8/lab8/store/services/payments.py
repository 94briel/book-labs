import os
from contextlib import asynccontextmanager
from itertools import count
from typing import Annotated

import httpx
from fastapi import Header, HTTPException
from prometheus_client import Gauge
from pydantic import BaseModel, Field

from services import bus
from services.common import check_dependency, create_app, log, outbound_headers


@asynccontextmanager
async def lifespan(app):
    await bus.connect()
    await bus.subscribe("payments", ["inventory.reserved"], on_event)
    yield
    await bus.close()


app = create_app("Payments service", seed_cache={"fx:EUR": 1.08, "fx:GBP": 1.27, "fx:JPY": 0.0067},
                 lifespan=lifespan)

DECLINE_ABOVE = 1_000
CARD_NETWORK_URL = os.environ.get("CARD_NETWORK_URL", "http://card-network:8000")
CARD_NETWORK_TIMEOUT = 2.0
UNSETTLED = Gauge("fleet_unsettled_payments", "Captured payments waiting for settlement")
unsettled: list[dict] = []
payment_ids = count(1)


class PaymentIn(BaseModel):
    order_id: int = Field(ge=1)
    amount: float = Field(gt=0, le=10_000)


class RefundIn(BaseModel):
    payment_id: int = Field(ge=1)


async def authorize(payment: PaymentIn) -> None:
    try:
        async with httpx.AsyncClient(timeout=CARD_NETWORK_TIMEOUT) as client:
            response = await client.post(f"{CARD_NETWORK_URL}/authorizations", json=payment.model_dump(),
                                         headers=outbound_headers())
        response.raise_for_status()
    except httpx.TimeoutException:
        log("WARN", f"card network did not answer within {CARD_NETWORK_TIMEOUT} s for order {payment.order_id}")
        raise HTTPException(status_code=503, detail="The card network did not answer in time")
    except httpx.HTTPError as error:
        log("WARN", f"card network failed for order {payment.order_id} ({type(error).__name__})")
        raise HTTPException(status_code=503, detail="The card network is unavailable")


@app.get("/payments")
async def list_unsettled() -> dict:
    await check_dependency("card network")
    return {"unsettled": len(unsettled), "amount": round(sum(p["amount"] for p in unsettled), 2)}


charges: dict[str, dict] = {}


@app.post("/payments", status_code=201)
async def capture(payment: PaymentIn, idempotency_key: Annotated[str | None, Header()] = None) -> dict:
    if idempotency_key in charges:
        log("INFO", f"payment {charges[idempotency_key]['id']} replayed for idempotency key {idempotency_key}")
        return charges[idempotency_key]
    await check_dependency("card network")
    if payment.amount > DECLINE_ABOVE:
        log("WARN", f"payment for order {payment.order_id} declined, {payment.amount:.2f} is over the card limit")
        raise HTTPException(status_code=402, detail="Card declined")
    await authorize(payment)
    if idempotency_key in charges:
        log("INFO", f"payment {charges[idempotency_key]['id']} replayed for idempotency key {idempotency_key}")
        return charges[idempotency_key]
    record = {"id": next(payment_ids), **payment.model_dump()}
    unsettled.append(record)
    UNSETTLED.set(len(unsettled))
    if idempotency_key:
        charges[idempotency_key] = record
    log("INFO", f"payment {record['id']} captured for order {payment.order_id}, {payment.amount:.2f}")
    return record


class SettlementIn(BaseModel):
    batch_id: str = Field(min_length=1, max_length=64)
    payment_ids: list[int]


settlements: dict[str, dict] = {}
settled_ids: set[int] = set()


@app.get("/payments/unsettled")
async def unsettled_payments() -> list[dict]:
    return unsettled


@app.post("/settlements")
async def settle(batch: SettlementIn) -> dict:
    if batch.batch_id in settlements:
        log("INFO", f"settlement {batch.batch_id} already done, replaying its result")
        return settlements[batch.batch_id]
    chosen = set(batch.payment_ids)
    settled = [p for p in unsettled if p["id"] in chosen]
    unsettled[:] = [p for p in unsettled if p["id"] not in chosen]
    settled_ids.update(p["id"] for p in settled)
    UNSETTLED.set(len(unsettled))
    settlements[batch.batch_id] = {"batch_id": batch.batch_id, "settled": len(settled),
                                   "amount": round(sum(p["amount"] for p in settled), 2)}
    log("INFO", f"settlement {batch.batch_id}: {len(settled)} payments, {settlements[batch.batch_id]['amount']:.2f}")
    return settlements[batch.batch_id]


@app.post("/refunds")
async def refund(request: RefundIn) -> dict:
    if request.payment_id in settled_ids:
        raise HTTPException(status_code=409, detail=f"Payment {request.payment_id} is already settled")
    payment = next((p for p in unsettled if p["id"] == request.payment_id), None)
    if payment is None:
        return {"payment_id": request.payment_id, "refunded": False}
    unsettled.remove(payment)
    UNSETTLED.set(len(unsettled))
    log("INFO", f"payment {payment['id']} refunded for order {payment['order_id']}, {payment['amount']:.2f}")
    return {"payment_id": payment["id"], "refunded": True}


async def on_event(routing_key: str, event: dict) -> None:
    try:
        payment = await capture(PaymentIn.model_validate(event), event.get("charge_key"))
    except HTTPException as error:
        if error.status_code != 402:
            raise
        await bus.publish("payment.failed", {"order_id": event["order_id"], "reason": error.detail})
        return
    await bus.publish("payment.completed", {**event, "payment_id": payment["id"]})
