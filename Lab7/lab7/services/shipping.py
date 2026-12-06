# services/shipping.py
"""The shipping service, which books a courier for every order that has been paid for."""
from contextlib import asynccontextmanager

from fastapi import HTTPException
from pydantic import BaseModel, Field

from services import bus
from services.common import check_dependency, create_app, log


@asynccontextmanager
async def lifespan(app):
    await bus.connect()
    await bus.subscribe("shipping", ["payment.completed"], on_event)
    yield
    await bus.close()


app = create_app("Shipping service", seed_cache={}, lifespan=lifespan)

shipments: dict[int, dict] = {}


class ShipmentIn(BaseModel):
    order_id: int = Field(ge=1)
    item: str = Field(min_length=1, max_length=40)
    quantity: int = Field(ge=1, le=10)


@app.post("/shipments", status_code=201)
async def schedule(shipment: ShipmentIn) -> dict:
    await check_dependency("carrier")
    if shipment.order_id not in shipments:
        shipments[shipment.order_id] = {**shipment.model_dump(), "tracking": f"TRK-{shipment.order_id}", "label": None}
        try:
            await bus.send("shipping.labels", shipment.model_dump())
        except Exception:
            del shipments[shipment.order_id]
            raise
        log("INFO", f"order {shipment.order_id} shipment scheduled, {shipment.quantity} x {shipment.item}, label queued")
    return shipments[shipment.order_id]


@app.get("/shipments/{order_id}")
async def get_shipment(order_id: int) -> dict:
    if order_id not in shipments:
        raise HTTPException(status_code=404, detail=f"No shipment for order {order_id}")
    return shipments[order_id]


class LabelIn(BaseModel):
    label: str = Field(min_length=1, max_length=80)


@app.put("/shipments/{order_id}/label")
async def store_label(order_id: int, body: LabelIn) -> dict:
    shipment = await get_shipment(order_id)
    if shipment["label"] == body.label:
        log("INFO", f"order {order_id} label {body.label} already stored, duplicate ignored")
    else:
        shipment["label"] = body.label
        log("INFO", f"order {order_id} label {body.label} stored")
    return shipment


async def on_event(routing_key: str, event: dict) -> None:
    await schedule(ShipmentIn.model_validate(event))
    await bus.publish("shipping.scheduled", {"order_id": event["order_id"]})
