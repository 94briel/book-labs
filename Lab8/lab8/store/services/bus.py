# services/bus.py
"""A thin layer over RabbitMQ: events on one topic exchange, and jobs on named work queues."""
import json
import os
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import datetime, timezone

import aio_pika

from services.common import correlation_id, log

AMQP_URL = os.environ.get("AMQP_URL", "amqp://store:store@rabbitmq:5672/")
EXCHANGE = "store.events"

Handler = Callable[[str, dict], Awaitable[None]]
broker: dict = {}
delivery: ContextVar[aio_pika.abc.AbstractIncomingMessage] = ContextVar("delivery")


async def connect() -> None:
    broker["connection"] = await aio_pika.connect_robust(AMQP_URL)
    broker["channel"] = await broker["connection"].channel()
    broker["exchange"] = await broker["channel"].declare_exchange(EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)


async def close() -> None:
    await broker["connection"].close()


def as_message(payload: dict) -> aio_pika.Message:
    return aio_pika.Message(
        json.dumps(payload).encode(),
        content_type="application/json",
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        message_id=uuid.uuid4().hex,
        correlation_id=correlation_id.get(),
    )


async def publish(routing_key: str, event: dict) -> None:
    stamped = {**event, "occurred_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    await broker["exchange"].publish(as_message(stamped), routing_key=routing_key)


async def send(queue_name: str, job: dict) -> None:
    """Point to point: the job waits in one named queue until a single consumer takes it."""
    await broker["channel"].declare_queue(queue_name, durable=True)
    await broker["channel"].default_exchange.publish(as_message(job), routing_key=queue_name)


async def subscribe(queue_name: str, routing_keys: list[str], handler: Handler) -> None:
    channel = await broker["connection"].channel()
    await channel.set_qos(prefetch_count=1)
    queue = await channel.declare_queue(queue_name, durable=True)
    for key in routing_keys:
        await queue.bind(EXCHANGE, routing_key=key)

    async def on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
        delivery.set(message)
        correlation_id.set(message.correlation_id or "-")
        if message.redelivered:
            log("WARN", f"{message.routing_key} redelivered, message {message.message_id}")
        async with message.process(requeue=True):
            await handler(message.routing_key, json.loads(message.body))

    await queue.consume(on_message)
