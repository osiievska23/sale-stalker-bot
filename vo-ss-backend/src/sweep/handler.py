from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from monitoring.apply_result import apply_scrape_result
from monitoring.notifier import format_sweep_summary, send_notification
from monitoring.price_diff import ChangeType
from shared.db import get_item, scan_all_monitorings, update_monitoring
from shared.log import setup_logging
from shared.models import AvailabilityStatus, Monitoring
from shared.scraper_client import ScraperUnavailableError, result_to_scraped_product, scrape_urls_batch
from shared.scrape_retry_schema import ScrapeRetryMessage
from shared.kafka_producer import enqueue_retry

setup_logging()
log = logging.getLogger(__name__)

_CHUNK_SIZE = 50


@dataclass
class MonitorStats:
    shops_checked: int = 0
    price_changes_detected: int = 0
    scrape_errors: int = 0
    retries_enqueued: int = 0


def _chunks(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


async def _handle_chunk(
    chunk: list[Monitoring],
    item_name_cache: dict[str, str],
    stats: MonitorStats,
    user_stats: dict[str, MonitorStats],
) -> None:
    def _user(telegram_user_id: str) -> MonitorStats:
        return user_stats.setdefault(telegram_user_id, MonitorStats())

    try:
        results = await scrape_urls_batch([m.product_url for m in chunk])
    except ScraperUnavailableError:
        for m in chunk:
            await enqueue_retry(ScrapeRetryMessage.from_monitoring(m, item_name_cache[m.item_id], reason="daily_sweep"))
            stats.retries_enqueued += 1
            _user(m.telegram_user_id).retries_enqueued += 1
        return

    for m, result in zip(chunk, results):
        if result.get("status") == "ERROR":
            update_monitoring(m.model_copy(update={"availability_status": AvailabilityStatus.UNKNOWN}))
            stats.scrape_errors += 1
            _user(m.telegram_user_id).scrape_errors += 1
            continue
        scraped = result_to_scraped_product(result)
        change = await apply_scrape_result(m, item_name_cache[m.item_id], scraped)
        stats.shops_checked += 1
        _user(m.telegram_user_id).shops_checked += 1
        if change != ChangeType.NO_CHANGE:
            stats.price_changes_detected += 1
            _user(m.telegram_user_id).price_changes_detected += 1


async def run_sweep() -> MonitorStats:
    log.info("sweep_start", extra={"action": "sweep_start"})

    monitorings = scan_all_monitorings()
    stats = MonitorStats()
    user_stats: dict[str, MonitorStats] = {}

    if not monitorings:
        log.info("no_monitorings_found", extra={"action": "no_monitorings_found"})
        return stats

    item_name_cache: dict[str, str] = {}
    for m in monitorings:
        if m.item_id not in item_name_cache:
            item = get_item(m.telegram_user_id, m.item_id)
            item_name_cache[m.item_id] = item.name if item else m.item_id

    for chunk in _chunks(monitorings, _CHUNK_SIZE):
        await _handle_chunk(chunk, item_name_cache, stats, user_stats)

    for telegram_user_id, u in user_stats.items():
        await send_notification(
            telegram_user_id,
            format_sweep_summary(u.shops_checked, u.price_changes_detected, u.scrape_errors + u.retries_enqueued),
        )

    log.info(
        "sweep_complete: checked=%d changes=%d errors=%d retries=%d",
        stats.shops_checked, stats.price_changes_detected, stats.scrape_errors, stats.retries_enqueued,
        extra={"action": "sweep_complete"},
    )
    return stats


def lambda_handler(event: dict, context: object) -> dict:
    stats = asyncio.run(run_sweep())
    return {
        "shops_checked": stats.shops_checked,
        "price_changes_detected": stats.price_changes_detected,
        "scrape_errors": stats.scrape_errors,
        "retries_enqueued": stats.retries_enqueued,
    }
