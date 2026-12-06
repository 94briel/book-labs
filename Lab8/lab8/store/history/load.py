import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

from aiokafka import AIOKafkaProducer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.admin.config_resource import ConfigResource, ConfigResourceType

from services import payments

KAFKA_URL = os.environ.get("KAFKA_URL", "redpanda:9092")
TOPIC = "order-events"
TABLES = ("payments", "settlements", "refund_refusals")
week = json.loads(Path(__file__).with_name("week-2026-11-09.json").read_text())


def missing_rows() -> int:
    connection = payments.db()
    connection.executescript(payments.SCHEMA)
    missing = 0
    for table in TABLES:
        for row in week[table]:
            key = next(iter(row))
            stored = connection.execute(f"SELECT * FROM {table} WHERE {key} = ?", (row[key],)).fetchone()
            if stored is None:
                missing += 1
            elif dict(stored) != row:
                raise SystemExit(f"[history] {table} already holds a different row under {key} {row[key]}; "
                                 "run ./reset.sh to start again from empty volumes")
    return missing


async def write_events() -> None:
    admin = AIOKafkaAdminClient(bootstrap_servers=KAFKA_URL)
    await admin.start()
    try:
        await admin.create_topics([NewTopic(TOPIC, num_partitions=1, replication_factor=1)])
        await admin.alter_configs([ConfigResource(ConfigResourceType.TOPIC, TOPIC, configs={"retention.ms": "-1"})])
    finally:
        await admin.close()
    producer = AIOKafkaProducer(bootstrap_servers=KAFKA_URL, acks="all")
    await producer.start()
    try:
        for event in week["events"]:
            value = event["value"]
            await producer.send_and_wait(
                TOPIC,
                value=json.dumps(value).encode(),
                key=str(value["order_id"]).encode(),
                headers=[("message_id", event["message_id"].encode()), ("correlation_id", event["correlation_id"].encode())],
                timestamp_ms=int(datetime.fromisoformat(value["occurred_at"]).timestamp() * 1000),
            )
    finally:
        await producer.stop()


def write_rows() -> None:
    connection = payments.db()
    connection.execute("BEGIN IMMEDIATE")
    for table in TABLES:
        for row in week[table]:
            connection.execute(f"INSERT OR IGNORE INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                               tuple(row.values()))
    connection.execute("COMMIT")


if __name__ == "__main__":
    if missing_rows() == 0:
        print(f"[history] week of {week['week']} already loaded, nothing to do", flush=True)
    else:
        asyncio.run(write_events())
        write_rows()
        print(f"[history] week of {week['week']} loaded: {len(week['events'])} events into {TOPIC}, "
              f"{len(week['payments'])} payments, {len(week['settlements'])} settlement batches, "
              f"{len(week['refund_refusals'])} refused refund", flush=True)
