from __future__ import annotations

import logging

from aiokafka import AIOKafkaProducer

from shared.config import settings
from shared.kafka_auth import kafka_client_kwargs
from shared.scrape_retry_schema import ScrapeRetryMessage

log = logging.getLogger(__name__)


async def _send(topic: str, message: ScrapeRetryMessage) -> None:
    producer = AIOKafkaProducer(
        bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
        **kafka_client_kwargs(),
    )
    await producer.start()
    try:
        await producer.send_and_wait(
            topic,
            key=message.kafka_key().encode(),
            value=message.model_dump_json().encode(),
        )
    finally:
        await producer.stop()


async def enqueue_retry(message: ScrapeRetryMessage) -> None:
    await _send(settings.KAFKA_RETRY_TOPIC, message)
    log.info(
        "retry_enqueued",
        extra={
            "action": "retry_enqueued",
            "item_id": message.item_id,
            "shop_id": message.shop_id,
            "reason": message.reason,
            "attempt_count": message.attempt_count,
        },
    )


async def enqueue_dead_letter(message: ScrapeRetryMessage) -> None:
    await _send(settings.KAFKA_DEAD_LETTER_TOPIC, message)
    log.warning(
        "retry_dead_lettered",
        extra={
            "action": "retry_dead_lettered",
            "item_id": message.item_id,
            "shop_id": message.shop_id,
            "reason": message.reason,
            "attempt_count": message.attempt_count,
        },
    )
