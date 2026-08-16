from __future__ import annotations

import logging
import time

from shared.config import settings
from shared.scrape_retry_schema import ScrapeRetryMessage
from shared.sqs_producer import get_sqs_client

log = logging.getLogger(__name__)

_SQS_MAX_BATCH = 10


async def poll_batch(max_messages: int = 200, timeout_ms: int = 5000) -> list[ScrapeRetryMessage]:
    """Read and delete a bounded batch from the retry queue.

    Each received batch (up to 10 messages, SQS's per-call cap) is deleted
    immediately — messages not yet ready to retry are republished as-is by the
    caller, not left in-flight, so a slow/backed-off message never blocks
    anything behind it.
    """
    sqs = get_sqs_client()
    deadline = time.monotonic() + timeout_ms / 1000
    messages: list[ScrapeRetryMessage] = []

    while len(messages) < max_messages and time.monotonic() < deadline:
        batch_size = min(_SQS_MAX_BATCH, max_messages - len(messages))
        resp = sqs.receive_message(
            QueueUrl=settings.SQS_RETRY_QUEUE_URL,
            MaxNumberOfMessages=batch_size,
            WaitTimeSeconds=1,
        )
        received = resp.get("Messages", [])
        if not received:
            break
        _delete_batch(sqs, [m["ReceiptHandle"] for m in received])
        for m in received:
            try:
                messages.append(ScrapeRetryMessage.model_validate_json(m["Body"]))
            except Exception:
                log.exception("bad_retry_message", extra={"action": "bad_retry_message"})

    return messages


def _delete_batch(sqs, receipt_handles: list[str]) -> None:
    resp = sqs.delete_message_batch(
        QueueUrl=settings.SQS_RETRY_QUEUE_URL,
        Entries=[{"Id": str(i), "ReceiptHandle": rh} for i, rh in enumerate(receipt_handles)],
    )
    for failure in resp.get("Failed", []):
        log.warning("retry_delete_failed", extra={"action": "retry_delete_failed", **failure})
