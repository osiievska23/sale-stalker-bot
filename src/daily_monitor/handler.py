from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from shared.config import settings
from shared.db import get_item, get_monitorings_for_item, put_price_history, scan_all_monitorings, update_monitoring
from shared.models import AvailabilityStatus, Monitoring, PriceHistoryEntry

from daily_monitor.notifier import format_notification, send_notification
from daily_monitor.price_diff import ChangeType, diff_price
from daily_monitor.scrapers.generic import GenericScraper

log = logging.getLogger(__name__)


@dataclass
class MonitorStats:
    shops_checked: int = 0
    price_changes_detected: int = 0
    scrape_errors: int = 0


async def _process_shop(
    monitoring: Monitoring,
    item_name: str,
    scraper: GenericScraper,
    sem: asyncio.Semaphore,
    stats: MonitorStats,
) -> None:
    async with sem:
        try:
            scraped = await scraper.scrape(monitoring.product_url)
        except Exception as exc:
            log.warning("Scrape failed for %s: %s", monitoring.product_url, exc)
            update_monitoring(monitoring.model_copy(update={"availability_status": AvailabilityStatus.UNKNOWN}))
            stats.scrape_errors += 1
            return

    stats.shops_checked += 1
    event = diff_price(monitoring, scraped)

    if event.change_type == ChangeType.NO_CHANGE:
        return

    update_monitoring(monitoring.model_copy(update={
        "current_price": scraped.price,
        "availability_status": scraped.availability,
    }))

    checked_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    put_price_history(PriceHistoryEntry(
        item_id=monitoring.item_id,
        checked_at_shop_id=f"{checked_at}#{monitoring.shop_id}",
        shop_id=monitoring.shop_id,
        shop_name=monitoring.shop_name,
        change_type=event.change_type.value,
        old_price=event.old_price,
        new_price=event.new_price,
        availability_status=scraped.availability,
    ))

    text = format_notification(event, item_name)
    if text:
        await send_notification(monitoring.telegram_user_id, text)

    stats.price_changes_detected += 1


async def run_monitor(item_id: str | None = None) -> MonitorStats:
    monitorings = get_monitorings_for_item(item_id) if item_id is not None else scan_all_monitorings()

    if not monitorings:
        log.info("No monitorings found.")
        return MonitorStats()

    item_name_cache: dict[str, str] = {}
    for m in monitorings:
        if m.item_id not in item_name_cache:
            item = get_item(m.telegram_user_id, m.item_id)
            item_name_cache[m.item_id] = item.name if item else m.item_id

    scraper = GenericScraper()
    sem = asyncio.Semaphore(settings.SCRAPE_CONCURRENCY)
    stats = MonitorStats()

    await asyncio.gather(*[
        _process_shop(m, item_name_cache[m.item_id], scraper, sem, stats)
        for m in monitorings
    ])

    log.info(
        "Monitor complete: checked=%d changes=%d errors=%d",
        stats.shops_checked, stats.price_changes_detected, stats.scrape_errors,
    )
    return stats


def lambda_handler(event: dict, context: object) -> dict:
    item_id: str | None = (event or {}).get("item_id")
    stats = asyncio.run(run_monitor(item_id))
    return {
        "shops_checked": stats.shops_checked,
        "price_changes_detected": stats.price_changes_detected,
        "scrape_errors": stats.scrape_errors,
    }
