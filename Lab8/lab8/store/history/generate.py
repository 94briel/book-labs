import json
import random
from datetime import datetime, timedelta, timezone

SEED = 20261109
PRICES = {"tv": 499, "phone": 299, "chromecast": 39}
BUSINESS_DAYS = [datetime(2026, 11, day, tzinfo=timezone.utc) for day in (9, 10, 11, 12, 13)]
BATCH_DAYS = [datetime(2026, 11, day, 2, tzinfo=timezone.utc) for day in (9, 10, 11, 12, 16)]
OUTAGE = (datetime(2026, 11, 13, 9, tzinfo=timezone.utc), datetime(2026, 11, 13, 13, 40, tzinfo=timezone.utc))
FIRST_ID = 900_001

rng = random.Random(SEED)


def at(day: int, hour: int, minute: int, second: int) -> datetime:
    return datetime(2026, 11, day, hour, minute, second, tzinfo=timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def hex_id(bits: int) -> str:
    return f"{rng.getrandbits(bits):0{bits // 4}x}"


def random_order(day: datetime) -> dict:
    while True:
        placed = day + timedelta(seconds=rng.randint(8 * 3600, 20 * 3600))
        if not OUTAGE[0] <= placed < OUTAGE[1]:
            return {"placed": placed, "path": "async", "booking_delay": timedelta(seconds=rng.randint(20, 1800))}


orders = [random_order(day) for day in BUSINESS_DAYS for _ in range(10)] + [
    {"placed": at(11, 10, 14, 58), "path": "async", "booking_delay": timedelta(hours=4)},
    {"placed": at(13, 9, 4, 10), "path": "async", "booked": at(13, 13, 40, 5)},
    {"placed": at(13, 9, 31, 38), "path": "async", "booked": at(13, 13, 40, 7)},
    {"placed": at(13, 11, 20, 5), "path": "async", "booked": at(13, 13, 40, 9)},
    {"placed": at(10, 1, 59, 55), "path": "sync", "refund": at(10, 2, 0, 5)},
    {"placed": at(11, 15, 42, 8), "path": "sync", "refund": at(11, 15, 42, 13)},
]
orders.sort(key=lambda order: order["placed"])

payments, settlements, refusals, events = [], [], [], []
for order_id, order in enumerate(orders, start=5001):
    item = rng.choice(list(PRICES))
    quantity = rng.randint(1, 2)
    captured = order["placed"] + timedelta(seconds=2)
    payment = {"id": FIRST_ID + len(payments), "order_id": order_id, "amount": float(PRICES[item] * quantity),
               "idempotency_key": hex_id(128), "captured_at": stamp(captured), "batch_id": None, "refunded_at": None}
    payments.append(payment)
    order.update(order_id=order_id, payment=payment)
    if order["path"] == "sync":
        continue
    placed = {"order_id": order_id, "item": item, "quantity": quantity, "amount": payment["amount"],
              "charge_key": payment["idempotency_key"]}
    booked = order.get("booked") or captured + order["booking_delay"]
    correlation_id = hex_id(32)
    for kind, payload, moment in (
        ("order.placed", placed, order["placed"]),
        ("inventory.reserved", placed, order["placed"] + timedelta(seconds=1)),
        ("payment.completed", {**placed, "payment_id": payment["id"]}, captured),
        ("shipping.scheduled", {"order_id": order_id}, booked),
    ):
        events.append({"message_id": hex_id(128), "correlation_id": correlation_id,
                       "value": {"type": kind, **payload, "occurred_at": stamp(moment)}})

for scheduled in BATCH_DAYS:
    for order in orders:
        if "refund" in order and order["refund"] < scheduled and not order["payment"]["batch_id"]:
            order["payment"]["refunded_at"] = stamp(order["refund"])
    batch_id = f"settle-{stamp(scheduled)[:16]}"
    chosen = [p for p in payments if p["captured_at"] < stamp(scheduled) and not p["batch_id"] and not p["refunded_at"]]
    for payment in chosen:
        payment["batch_id"] = batch_id
    settlements.append({"batch_id": batch_id, "submitted_at": stamp(scheduled + timedelta(seconds=rng.randint(0, 3))),
                        "settled": len(chosen), "amount": round(sum(p["amount"] for p in chosen), 2)})

for order in orders:
    if "refund" in order and order["payment"]["batch_id"]:
        payment = order["payment"]
        refusals.append({"id": FIRST_ID + len(refusals), "payment_id": payment["id"], "order_id": order["order_id"],
                         "refused_at": stamp(order["refund"]), "reason": f"Payment {payment['id']} is already settled"})

events.sort(key=lambda event: event["value"]["occurred_at"])
print(json.dumps({"week": "2026-11-09", "seed": SEED, "payments": payments, "settlements": settlements,
                  "refund_refusals": refusals, "events": events}, indent=1))
