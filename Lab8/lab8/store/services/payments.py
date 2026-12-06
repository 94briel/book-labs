# services/payments.py
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

import httpx
from fastapi import Header, HTTPException
from prometheus_client import Gauge
from pydantic import BaseModel, Field

from services import bus
from services.common import check_dependency, create_app, log, outbound_headers

DB_PATH = os.environ.get("PAYMENTS_DB", "/data/payments.db")
CARD_NETWORK_URL = os.environ.get("CARD_NETWORK_URL", "http://card-network:8000")
CARD_NETWORK_TIMEOUT = 2.0  # seconds an authorization may take before the capture fails
DECLINE_ABOVE = 1_000
UNSETTLED = Gauge("fleet_unsettled_payments", "Captured payments waiting for settlement")

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, amount REAL NOT NULL,
    idempotency_key TEXT UNIQUE, captured_at TEXT NOT NULL, batch_id TEXT, refunded_at TEXT);
CREATE TABLE IF NOT EXISTS settlements (batch_id TEXT PRIMARY KEY, submitted_at TEXT NOT NULL,
    settled INTEGER NOT NULL, amount REAL NOT NULL);
CREATE TABLE IF NOT EXISTS refund_refusals (id INTEGER PRIMARY KEY, payment_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL, refused_at TEXT NOT NULL, reason TEXT NOT NULL);
"""


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def charged(idempotency_key: str | None) -> dict | None:
    row = db().execute("SELECT id, order_id, amount FROM payments WHERE idempotency_key = ?",
                       (idempotency_key,)).fetchone() if idempotency_key else None
    return dict(row) if row else None


def count_unsettled() -> None:
    UNSETTLED.set(db().execute("SELECT count(*) FROM payments WHERE batch_id IS NULL AND refunded_at IS NULL").fetchone()[0])


@asynccontextmanager
async def lifespan(app):
    db().executescript(SCHEMA)
    count_unsettled()
    await bus.connect()
    await bus.subscribe("payments", ["inventory.reserved"], on_event)
    yield
    await bus.close()


app = create_app("Payments service", seed_cache={"fx:EUR": 1.08, "fx:GBP": 1.27, "fx:JPY": 0.0067},
                 lifespan=lifespan)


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
    row = db().execute("SELECT count(*), coalesce(sum(amount), 0) FROM payments "
                       "WHERE batch_id IS NULL AND refunded_at IS NULL").fetchone()
    return {"unsettled": row[0], "amount": round(row[1], 2)}


@app.post("/payments", status_code=201)
async def capture(payment: PaymentIn, idempotency_key: Annotated[str | None, Header()] = None) -> dict:
    if known := charged(idempotency_key):
        log("INFO", f"payment {known['id']} replayed for idempotency key {idempotency_key}")
        return known
    await check_dependency("card network")
    if payment.amount > DECLINE_ABOVE:
        log("WARN", f"payment for order {payment.order_id} declined, {payment.amount:.2f} is over the card limit")
        raise HTTPException(status_code=402, detail="Card declined")
    await authorize(payment)
    try:
        cursor = db().execute("INSERT INTO payments (order_id, amount, idempotency_key, captured_at) VALUES (?, ?, ?, ?)",
                              (payment.order_id, payment.amount, idempotency_key, now()))
    except sqlite3.IntegrityError:
        known = charged(idempotency_key)
        log("INFO", f"payment {known['id']} replayed for idempotency key {idempotency_key}")
        return known
    record = {"id": cursor.lastrowid, **payment.model_dump()}
    count_unsettled()
    log("INFO", f"payment {record['id']} captured for order {payment.order_id}, {payment.amount:.2f}")
    return record


class SettlementIn(BaseModel):
    batch_id: str = Field(min_length=1, max_length=64)
    payment_ids: list[int]


@app.get("/payments/unsettled")
async def unsettled_payments() -> list[dict]:
    rows = db().execute("SELECT id, order_id, amount FROM payments WHERE batch_id IS NULL AND refunded_at IS NULL")
    return [dict(row) for row in rows]


@app.get("/payments/{payment_id}")
async def get_payment(payment_id: int) -> dict:
    row = db().execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"No payment {payment_id}")
    return dict(row)


@app.post("/settlements")
async def settle(batch: SettlementIn) -> dict:
    connection = db()
    done = connection.execute("SELECT * FROM settlements WHERE batch_id = ?", (batch.batch_id,)).fetchone()
    if done:
        log("INFO", f"settlement {batch.batch_id} already done, replaying its result")
        return {key: done[key] for key in ("batch_id", "settled", "amount")}
    connection.execute("BEGIN IMMEDIATE")
    marks = ",".join("?" * len(batch.payment_ids)) or "NULL"
    chosen = connection.execute(f"SELECT id, amount FROM payments WHERE id IN ({marks}) "
                                "AND batch_id IS NULL AND refunded_at IS NULL", batch.payment_ids).fetchall()
    connection.executemany("UPDATE payments SET batch_id = ? WHERE id = ?", [(batch.batch_id, p["id"]) for p in chosen])
    result = {"batch_id": batch.batch_id, "settled": len(chosen), "amount": round(sum(p["amount"] for p in chosen), 2)}
    connection.execute("INSERT INTO settlements VALUES (?, ?, ?, ?)",
                       (batch.batch_id, now(), result["settled"], result["amount"]))
    connection.execute("COMMIT")
    count_unsettled()
    log("INFO", f"settlement {batch.batch_id}: {result['settled']} payments, {result['amount']:.2f}")
    return result


@app.post("/refunds")
async def refund(request: RefundIn) -> dict:
    connection = db()
    payment = connection.execute("SELECT * FROM payments WHERE id = ?", (request.payment_id,)).fetchone()
    if payment is None or payment["refunded_at"]:
        return {"payment_id": request.payment_id, "refunded": False}
    if payment["batch_id"]:
        reason = f"Payment {request.payment_id} is already settled"
        connection.execute("INSERT INTO refund_refusals (payment_id, order_id, refused_at, reason) VALUES (?, ?, ?, ?)",
                           (payment["id"], payment["order_id"], now(), reason))
        log("WARN", f"refund of payment {payment['id']} refused, it was settled in {payment['batch_id']}")
        raise HTTPException(status_code=409, detail=reason)
    connection.execute("UPDATE payments SET refunded_at = ? WHERE id = ?", (now(), payment["id"]))
    count_unsettled()
    log("INFO", f"payment {payment['id']} refunded for order {payment['order_id']}, {payment['amount']:.2f}")
    return {"payment_id": payment["id"], "refunded": True}


@app.get("/settlements")
async def list_settlements(day: str) -> list[dict]:
    batches = [dict(row) for row in db().execute(
        "SELECT * FROM settlements WHERE substr(submitted_at, 1, 10) = ? ORDER BY submitted_at", (day,))]
    for batch in batches:
        batch["payments"] = [dict(row) for row in db().execute(
            "SELECT id, order_id, amount, captured_at FROM payments WHERE batch_id = ? ORDER BY id", (batch["batch_id"],))]
    return batches


@app.get("/refunds/refused")
async def list_refused_refunds(day: str) -> list[dict]:
    rows = db().execute("SELECT r.*, p.batch_id FROM refund_refusals r JOIN payments p ON p.id = r.payment_id "
                        "WHERE substr(r.refused_at, 1, 10) = ? ORDER BY r.refused_at", (day,))
    return [dict(row) for row in rows]


async def on_event(routing_key: str, event: dict) -> None:
    try:
        payment = await capture(PaymentIn.model_validate(event), event.get("charge_key"))
    except HTTPException as error:
        if error.status_code != 402:
            raise
        await bus.publish("payment.failed", {"order_id": event["order_id"], "reason": error.detail})
        return
    await bus.publish("payment.completed", {**event, "payment_id": payment["id"]})
