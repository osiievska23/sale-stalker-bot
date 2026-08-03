from __future__ import annotations

import logging

from aiokafka import AIOKafkaConsumer

from shared.config import settings
from shared.kafka_auth import kafka_client_kwargs
from shared.scrape_retry_schema import CONSUMER_GROUP_ID, ScrapeRetryMessage

log = logging.getLogger(__name__)


async def poll_batch(max_messages: int = 200, timeout_ms: int = 5000) -> list[ScrapeRetryMessage]:
    """Read and commit a bounded batch from the retry topic.

    Offsets are committed immediately after reading — messages not yet ready to
    retry (per backoff) are republished as-is by the caller, not left uncommitted,
    so a slow/backed-off message never blocks everything behind it on its partition.
    """
    consumer = AIOKafkaConsumer(
        settings.KAFKA_RETRY_TOPIC,
        bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
        group_id=CONSUMER_GROUP_ID,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        **kafka_client_kwargs(),
    )
    await consumer.start()
    try:
        batches = await consumer.getmany(timeout_ms=timeout_ms, max_records=max_messages)
        messages: list[ScrapeRetryMessage] = []
        for records in batches.values():
            for record in records:
                try:
                    messages.append(ScrapeRetryMessage.model_validate_json(record.value))
                except Exception:
                    log.exception("bad_retry_message", extra={"action": "bad_retry_message"})
        await consumer.commit()
        return messages
    finally:
        await consumer.stop()
