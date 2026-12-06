# services/recorder.py
"""The recorder, which copies every store event from RabbitMQ into the order-events stream."""
import asyncio
import json
import os

from aiokafka import AIOKafkaProducer

from services import bus
from services.common import correlation_id, log

KAFKA_URL = os.environ.get("KAFKA_URL", "redpanda:9092")
TOPIC = "order-events"


async def main() -> None:
    producer = AIOKafkaProducer(bootstrap_servers=KAFKA_URL, acks="all")
    await producer.start()

    async def record(routing_key: str, event: dict) -> None:
        stored = await producer.send_and_wait(
            TOPIC,
            value=json.dumps({"type": routing_key, **event}).encode(),
            key=str(event["order_id"]).encode(),
            headers=[("message_id", bus.delivery.get().message_id.encode()),
                     ("correlation_id", correlation_id.get().encode())],
        )
        log("INFO", f"{routing_key} for order {event['order_id']} recorded at offset {stored.offset}")

    await bus.connect()
    await bus.subscribe("recorder", ["#"], record)
    await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
