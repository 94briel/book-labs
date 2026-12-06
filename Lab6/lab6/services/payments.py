# services/payments.py
"""The payments service, which captures payments and holds them until settlement."""
from itertools import count

from prometheus_client import Gauge
from pydantic import BaseModel, Field

from services.common import check_dependency, create_app, log

app = create_app("Payments service", seed_cache={"fx:EUR": 1.08, "fx:GBP": 1.27, "fx:JPY": 0.0067})

UNSETTLED = Gauge("fleet_unsettled_payments", "Captured payments waiting for settlement")
unsettled: list[dict] = []
payment_ids = count(1)


class PaymentIn(BaseModel):
    order_id: int = Field(ge=1)
    amount: float = Field(gt=0, le=10_000)


@app.get("/payments")
async def list_unsettled() -> dict:
    await check_dependency("card network")
    return {"unsettled": len(unsettled), "amount": round(sum(p["amount"] for p in unsettled), 2)}


@app.post("/payments", status_code=201)
async def capture(payment: PaymentIn) -> dict:
    await check_dependency("card network")
    record = {"id": next(payment_ids), **payment.model_dump()}
    unsettled.append(record)
    UNSETTLED.set(len(unsettled))
    log("INFO", f"payment {record['id']} captured for order {payment.order_id}, {payment.amount:.2f}")
    return record
