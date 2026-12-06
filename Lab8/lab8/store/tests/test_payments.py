import asyncio
import os
import tempfile
import threading
import time

import httpx
import uvicorn
from fastapi import FastAPI

os.environ["PAYMENTS_DB"] = os.path.join(tempfile.mkdtemp(), "payments.db")
os.environ["CARD_NETWORK_URL"] = "http://127.0.0.1:9001"

from fastapi.testclient import TestClient

from services import payments

stub = FastAPI()


@stub.post("/authorizations")
async def authorize(charge: dict) -> dict:
    time.sleep(0.1)
    return {"approved": True}


threading.Thread(target=uvicorn.run, args=(stub,), kwargs={"port": 9001, "log_level": "warning"}, daemon=True).start()
for _ in range(100):
    try:
        httpx.post("http://127.0.0.1:9001/authorizations", json={})
        break
    except httpx.TransportError:
        time.sleep(0.1)
payments.db().executescript(payments.SCHEMA)
client = TestClient(payments.app)


def test_capture_is_recorded_with_its_time():
    payment = client.post("/payments", json={"order_id": 1, "amount": 25.0}).json()
    stored = client.get(f"/payments/{payment['id']}").json()
    assert stored["captured_at"] and stored["batch_id"] is None


def test_same_idempotency_key_charges_once():
    first = client.post("/payments", json={"order_id": 2, "amount": 10.0}, headers={"Idempotency-Key": "k-2"}).json()
    second = client.post("/payments", json={"order_id": 2, "amount": 10.0}, headers={"Idempotency-Key": "k-2"}).json()
    assert first["id"] == second["id"]


def test_charge_over_the_limit_is_declined():
    assert client.post("/payments", json={"order_id": 3, "amount": 1500.0}).status_code == 402


def test_refund_after_settlement_is_refused_and_recorded():
    payment = client.post("/payments", json={"order_id": 4, "amount": 40.0}).json()
    client.post("/settlements", json={"batch_id": "settle-test", "payment_ids": [payment["id"]]})
    assert client.post("/refunds", json={"payment_id": payment["id"]}).status_code == 409
    refused = client.get("/refunds/refused", params={"day": time.strftime("%Y-%m-%d", time.gmtime())}).json()
    assert [r["payment_id"] for r in refused] == [payment["id"]]


def test_retries_racing_with_one_key_charge_once():
    async def twice():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=payments.app), base_url="http://payments") as racing:
            return await asyncio.gather(*(racing.post("/payments", json={"order_id": 5, "amount": 12.0},
                                                      headers={"Idempotency-Key": "k-5"}) for _ in range(2)))
    first, second = asyncio.run(twice())
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


def test_slow_card_network_fails_the_capture_with_503(monkeypatch):
    monkeypatch.setattr(payments, "CARD_NETWORK_TIMEOUT", 0.05)
    assert client.post("/payments", json={"order_id": 6, "amount": 20.0}).status_code == 503


def test_unreachable_card_network_fails_the_capture_with_503(monkeypatch):
    monkeypatch.setattr(payments, "CARD_NETWORK_URL", "http://127.0.0.1:9")
    assert client.post("/payments", json={"order_id": 7, "amount": 20.0}).status_code == 503
