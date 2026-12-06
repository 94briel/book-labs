# services/orders.py
"""The orders service, where customers place orders and leave a note for the courier."""
from itertools import count

from pydantic import BaseModel, Field

from services.common import check_dependency, create_app, log, state

app = create_app("Orders service", seed_cache={"stock:tv": 12, "stock:phone": 30, "stock:chromecast": 55})

orders: list[dict] = []
order_ids = count(1001)


class OrderIn(BaseModel):
    item: str = Field(min_length=1, max_length=40)
    quantity: int = Field(ge=1, le=10)
    note: str = Field(default="", max_length=500)


@app.get("/orders")
async def list_orders() -> list[dict]:
    await check_dependency("inventory")
    return orders[-20:]


@app.post("/orders", status_code=201)
async def place_order(order: OrderIn) -> dict:
    order_id = next(order_ids)
    if state["degraded"]:
        log("ERROR", f"order {order_id} failed, inventory timed out, note={order.note!r}")
    await check_dependency("inventory")
    record = {"id": order_id, **order.model_dump()}
    orders.append(record)
    log("INFO", f"order {order_id} accepted, {order.quantity} x {order.item}, note={order.note!r}")
    return record
