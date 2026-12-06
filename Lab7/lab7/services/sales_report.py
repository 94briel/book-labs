# services/sales_report.py
"""The sales report, which reads the order-events stream from where it last stopped."""
import asyncio
import json
import os
import sys

from aiokafka import AIOKafkaConsumer, TopicPartition

KAFKA_URL = os.environ.get("KAFKA_URL", "redpanda:9092")
PARTITION = TopicPartition("order-events", 0)


async def main(from_beginning: bool) -> None:
    consumer = AIOKafkaConsumer(bootstrap_servers=KAFKA_URL, group_id="sales-report",
                                enable_auto_commit=False, auto_offset_reset="earliest")
    await consumer.start()
    try:
        consumer.assign([PARTITION])
        if from_beginning:
            await consumer.seek_to_beginning(PARTITION)
        start = await consumer.position(PARTITION)
        end = (await consumer.end_offsets([PARTITION]))[PARTITION]
        seen: set[str] = set()
        counts = {"order.placed": 0, "shipping.scheduled": 0, "payment.failed": 0, "inventory.rejected": 0}
        revenue = duplicates = 0
        cancelled: list[str] = []
        while await consumer.position(PARTITION) < end:
            for record in (await consumer.getmany(PARTITION, timeout_ms=1000)).get(PARTITION, []):
                message_id = dict(record.headers)["message_id"].decode()
                if message_id in seen:
                    duplicates += 1
                    continue
                seen.add(message_id)
                event = json.loads(record.value)
                if event["type"] in counts:
                    counts[event["type"]] += 1
                if event["type"] == "payment.completed":
                    revenue += event["amount"]
                if event["type"] in ("payment.failed", "inventory.rejected"):
                    cancelled.append(dict(record.headers).get("correlation_id", b"-").decode())
        end = await consumer.position(PARTITION)
        await consumer.commit()
    finally:
        await consumer.stop()
    print(f"[sales-report] offsets {start} to {end}: {end - start} events, {duplicates} duplicates skipped")
    print(f"[sales-report] placed {counts['order.placed']}, confirmed {counts['shipping.scheduled']}, "
          f"cancelled {counts['payment.failed'] + counts['inventory.rejected']}, revenue {revenue:.2f}")
    if cancelled:
        print(f"[sales-report] cancelled orders to investigate: {', '.join(f'cid={cid}' for cid in cancelled)}")


if __name__ == "__main__":
    asyncio.run(main("--from-beginning" in sys.argv))
