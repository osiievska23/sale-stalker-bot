from __future__ import annotations

import logging

import boto3

from shared.config import settings
from shared.scrape_retry_schema import ScrapeRetryMessage

log = logging.getLogger(__name__)


def get_sqs_client():
    kwargs: dict = {"region_name": settings.AWS_DEFAULT_REGION}
    if settings.SQS_ENDPOINT_URL:
        kwargs["endpoint_url"] = settings.SQS_ENDPOINT_URL
    return boto3.client("sqs", **kwargs)


def _send(queue_url: str, message: ScrapeRetryMessage, delay_seconds: int = 0) -> None:
    get_sqs_client().send_message(
        QueueUrl=queue_url,
        MessageBody=message.model_dump_json(),
        DelaySeconds=delay_seconds,
    )


async def enqueue_retry(message: ScrapeRetryMessage, delay_seconds: int = 0) -> None:
    _send(settings.SQS_RETRY_QUEUE_URL, message, delay_seconds)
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
    _send(settings.SQS_DEAD_LETTER_QUEUE_URL, message)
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
