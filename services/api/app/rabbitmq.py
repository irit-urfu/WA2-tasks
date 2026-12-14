import asyncio
import json
import logging
import os
import uuid

import aio_pika

from app.database import get_connection
from app.events import update_author_names, invalidate_comment_caches
from app.websocket import manager

logger = logging.getLogger(__name__)
CHANNELS = ("new_ad_channel", "user.renamed", "new_comment", "update_comment", "delete_comment")
MAX_ATTEMPTS = 3
_retry_counts = {}


def consumer_id():
    return os.getenv("HOSTNAME", "local")


def queue_name():
    return f"boardy.api.events.{consumer_id()}"


def dlq_name():
    return f"boardy.api.dlq.{consumer_id()}"


def dead_letter_routing_key():
    return consumer_id()


def amqp_url():
    return (
        f"amqp://{os.getenv('RABBITMQ_USER', 'boardy')}:{os.getenv('RABBITMQ_PASSWORD', 'boardy')}"
        f"@{os.getenv('RABBITMQ_HOST', 'rabbitmq')}:{os.getenv('RABBITMQ_PORT', '5672')}/"
    )


async def declare(channel):
    exchange = await channel.declare_exchange("boardy.events", aio_pika.ExchangeType.TOPIC, durable=True)
    dlx = await channel.declare_exchange("boardy.dlx", aio_pika.ExchangeType.DIRECT, durable=True)
    queue = await channel.declare_queue(
        queue_name(),
        durable=True,
        arguments={"x-queue-type": "quorum", "x-dead-letter-exchange": "boardy.dlx", "x-dead-letter-routing-key": dead_letter_routing_key(), "x-delivery-limit": MAX_ATTEMPTS},
    )
    dlq = await channel.declare_queue(dlq_name(), durable=True)
    await dlq.bind(dlx, routing_key=dead_letter_routing_key())
    for event_type in CHANNELS:
        await queue.bind(exchange, routing_key=event_type)


def is_processed(event_id):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute("SELECT event_id FROM processed_event_consumers WHERE event_id=%s AND consumer_id=%s", (event_id, consumer_id()))
            return cur.fetchone() is not None
    finally:
        db.close()


def mark_processed(event_id):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute("INSERT INTO processed_event_consumers (event_id, consumer_id) VALUES (%s, %s)", (event_id, consumer_id()))
        db.commit()
    finally:
        db.close()


def ensure_event_tables():
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS processed_event_consumers ("
                "event_id VARCHAR(64), "
                "consumer_id VARCHAR(255), "
                "processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
                "PRIMARY KEY (event_id, consumer_id))"
            )
        db.commit()
    finally:
        db.close()


async def publish_event(channel, payload):
    event = {"event_id": payload.get("event_id") or str(uuid.uuid4()), "type": channel, "data": payload}
    connection = await aio_pika.connect_robust(amqp_url())
    try:
        async with connection:
            amqp_channel = await connection.channel()
            await declare(amqp_channel)
            exchange = await amqp_channel.get_exchange("boardy.events", ensure=True)
            message = aio_pika.Message(
                json.dumps(event, ensure_ascii=False).encode(),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=event["event_id"],
                type=channel,
            )
            await exchange.publish(message, routing_key=channel)
            logger.info("rabbit.published event_id=%s type=%s", event["event_id"], channel)
    finally:
        await connection.close()
    return event["event_id"]


async def process_message(message):
    event = json.loads(message.body)
    event_id = event["event_id"]
    event_type = event["type"]
    if await asyncio.to_thread(is_processed, event_id):
        logger.info("rabbit.duplicate_skipped event_id=%s", event_id)
        _retry_counts.pop((consumer_id(), event_id), None)
        await message.ack()
        return
    if event_type == "user.renamed":
        data = event["data"]
        await asyncio.to_thread(update_author_names, int(data["id"]), data["new_name"])
        await invalidate_comment_caches()
        await manager.broadcast({"type": "user_renamed", **data})
    elif event_type == "new_ad_channel":
        await manager.broadcast({"type": "new_ad", "ad": event["data"]})
    else:
        await manager.broadcast({"type": event_type, **event["data"]})
    await asyncio.to_thread(mark_processed, event_id)
    _retry_counts.pop((consumer_id(), event_id), None)
    await message.ack()
    logger.info("rabbit.processed event_id=%s type=%s", event_id, event_type)


async def rabbit_consumer():
    while True:
        try:
            await asyncio.to_thread(ensure_event_tables)
            connection = await aio_pika.connect_robust(amqp_url())
            async with connection:
                channel = await connection.channel()
                await declare(channel)
                queue = await channel.get_queue(queue_name(), ensure=True)
                logger.info("rabbit.consumer_started queue=%s", queue_name())
                async with queue.iterator() as messages:
                    async for message in messages:
                        try:
                            await process_message(message)
                        except Exception as exc:
                            event = json.loads(message.body)
                            event_id = event.get("event_id", "unknown")
                            retry_key = (consumer_id(), event_id)
                            retries = _retry_counts.get(retry_key, 0) + 1
                            _retry_counts[retry_key] = retries
                            logger.error("rabbit.process_failed event_id=%s delivery_count=%d error=%s", event_id, retries, exc)
                            await asyncio.sleep(1)
                            if retries >= MAX_ATTEMPTS:
                                _retry_counts.pop(retry_key, None)
                                await message.nack(requeue=False)
                            else:
                                await message.nack(requeue=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("rabbit.consumer_error error=%s", type(exc).__name__)
            await asyncio.sleep(2)
