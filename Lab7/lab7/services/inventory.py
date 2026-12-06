# services/inventory.py
"""The inventory service, which holds the stock and reserves it for orders."""
from contextlib import asynccontextmanager

from fastapi import HTTPException
from pydantic import BaseModel, Field

from services import bus
from services.common import create_app, log


@asynccontextmanager
async def lifespan(app):
    await bus.connect()
    await bus.subscribe("inventory", ["order.placed", "payment.failed"], on_event)
    yield
    await bus.close()


app = create_app("Inventory service", seed_cache={}, lifespan=lifespan)

stock = {"tv": 12, "phone": 30, "chromecast": 55}
reservations: dict[int, dict] = {}


class ReservationIn(BaseModel):
    order_id: int = Field(ge=1)
    item: str = Field(min_length=1, max_length=40)
    quantity: int = Field(ge=1, le=10)


@app.get("/stock")
async def get_stock() -> dict:
    return stock


@app.post("/reservations", status_code=201)
async def reserve(reservation: ReservationIn) -> dict:
    if reservation.order_id in reservations:
        return reservations[reservation.order_id]
    available = stock.get(reservation.item, 0)
    if available < reservation.quantity:
        log("WARN", f"order {reservation.order_id} rejected, {reservation.quantity} x {reservation.item} wanted, {available} left")
        raise HTTPException(status_code=409, detail=f"Only {available} x {reservation.item} left in stock")
    stock[reservation.item] -= reservation.quantity
    reservations[reservation.order_id] = reservation.model_dump()
    log("INFO", f"order {reservation.order_id} reserved {reservation.quantity} x {reservation.item}, {stock[reservation.item]} left")
    return reservations[reservation.order_id]


@app.delete("/reservations/{order_id}")
async def release(order_id: int) -> dict:
    reservation = reservations.pop(order_id, None)
    if reservation is None:
        return {"order_id": order_id, "released": False}
    stock[reservation["item"]] += reservation["quantity"]
    log("INFO", f"order {order_id} released {reservation['quantity']} x {reservation['item']}, {stock[reservation['item']]} left")
    return {"order_id": order_id, "released": True}


async def on_event(routing_key: str, event: dict) -> None:
    if routing_key == "payment.failed":
        await release(event["order_id"])
        return
    try:
        await reserve(ReservationIn.model_validate(event))
    except HTTPException as error:
        await bus.publish("inventory.rejected", {"order_id": event["order_id"], "reason": error.detail})
        return
    await bus.publish("inventory.reserved", event)
