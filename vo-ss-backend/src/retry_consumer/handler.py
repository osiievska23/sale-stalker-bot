from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from monitoring.apply_result import apply_scrape_result
from retry_consumer.kafka_client import poll_batch
from shared.config import settings
from shared.db import update_monitoring
from shared.kafka_producer import enqueue_dead_letter, enqueue_retry
from shared.log import setup_logging
from shared.models import AvailabilityStatus, Monitoring
from shared.scraper_client import ScrapeFailedError, ScraperUnavailableError, scrape_url
from shared.scrape_retry_schema import ScrapeRetryMessage
from shared.telegram_client import send_message

setup_logging()
log = logging.getLogger(__name__)


@dataclass
class RetryStats:
    processed: int = 0
    resolved: int = 0
    requeued_waiting: int = 0
    requeued_after_failure: int = 0
    dead_lettered: int = 0


def _ready_to_retry(message: ScrapeRetryMessage, now: datetime) -> bool:
    if message.last_attempted_at is None:
        return True
    elapsed_minutes = (now - message.last_attempted_at).total_seconds() / 60
    return elapsed_minutes >= message.backoff_elapsed_minutes()


def _monitoring_from_message(message: ScrapeRetryMessage) -> Monitoring:
    return Monitoring(
        shop_id=message.shop_id,
        item_id=message.item_id,
        telegram_user_id=message.telegram_user_id,
        shop_name=message.shop_name,
        product_url=message.product_url,
        current_price=message.previous_price,
        availability_status=message.previous_availability_status,
    )


async def _handle_message(message: ScrapeRetryMessage, stats: RetryStats) -> None:
    now = datetime.now(timezone.utc)
    ctx = {"item_id": message.item_id, "shop_id": message.shop_id, "reason": message.reason}

    if not _ready_to_retry(message, now):
        await enqueue_retry(message)
        stats.requeued_waiting += 1
        return

    monitoring = _monitoring_from_message(message)

    try:
        scraped = await scrape_url(message.product_url)
    except ScrapeFailedError:
        # Deterministic content failure — not retry-worthy, matches today's behavior.
        update_monitoring(monitoring.model_copy(update={"availability_status": AvailabilityStatus.UNKNOWN}))
        stats.resolved += 1
        log.info("retry_content_failure_final", extra={"action": "retry_content_failure_final", **ctx})
        return
    except ScraperUnavailableError:
        attempt_count = message.attempt_count + 1
        if attempt_count >= settings.RETRY_MAX_ATTEMPTS:
            await enqueue_dead_letter(message.model_copy(update={"attempt_count": attempt_count, "last_attempted_at": now}))
            update_monitoring(monitoring.model_copy(update={"availability_status": AvailabilityStatus.UNKNOWN}))
            await send_message(
                chat_id=message.telegram_user_id,
                text=(
                    f"⚠️ We couldn't verify the price for <b>{message.item_name}</b> at "
                    f"{message.shop_name} after several attempts. You can check manually or re-add the shop."
                ),
                parse_mode="HTML",
            )
            stats.dead_lettered += 1
            log.warning("retry_exhausted", extra={"action": "retry_exhausted", **ctx})
        else:
            await enqueue_retry(message.model_copy(update={"attempt_count": attempt_count, "last_attempted_at": now}))
            stats.requeued_after_failure += 1
            log.info("retry_still_unavailable", extra={"action": "retry_still_unavailable", "attempt_count": attempt_count, **ctx})
        return

    await apply_scrape_result(monitoring, message.item_name, scraped)
    stats.resolved += 1
    log.info("retry_resolved", extra={"action": "retry_resolved", **ctx})


async def run_retry_poll() -> RetryStats:
    messages = await poll_batch()
    stats = RetryStats()
    for message in messages:
        stats.processed += 1
        await _handle_message(message, stats)
    return stats


def lambda_handler(event: dict, context: object) -> dict:
    stats = asyncio.run(run_retry_poll())
    return {
        "processed": stats.processed,
        "resolved": stats.resolved,
        "requeued_waiting": stats.requeued_waiting,
        "requeued_after_failure": stats.requeued_after_failure,
        "dead_lettered": stats.dead_lettered,
    }
