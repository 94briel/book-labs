from fastapi.testclient import TestClient

from services import payments


async def approve(payment: payments.PaymentIn) -> None:
    return None


def test_capture_returns_the_payment(monkeypatch):
    monkeypatch.setattr(payments, "authorize", approve)
    response = TestClient(payments.app).post("/payments", json={"order_id": 1, "amount": 25.0})
    assert response.status_code == 201 and response.json()["amount"] == 25.0
