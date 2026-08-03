from __future__ import annotations

import logging
from datetime import datetime, timezone

from monitoring.notifier import format_notification, send_notification
from monitoring.price_diff import ChangeType, diff_price
from shared.db import put_price_history, update_monitoring
from shared.models import Monitoring, PriceHistoryEntry
from shared.scraper_client import ScrapedProduct

log = logging.getLogger(__name__)


async def apply_scrape_result(
    monitoring: Monitoring, item_name: str, scraped: ScrapedProduct
) -> ChangeType:
    """Diff a fresh scrape result against stored state, persist it if changed, and notify the user.

    Shared by check_now.py's synchronous path, sweep.handler, and retry_consumer.handler —
    the one place that owns "what happens after we have a scrape result".
    """
    event = diff_price(monitoring, scraped)

    if event.change_type == ChangeType.NO_CHANGE:
        return event.change_type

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
        log.info(
            "notification_sent",
            extra={
                "action": "notification_sent",
                "item_id": monitoring.item_id,
                "shop_id": monitoring.shop_id,
                "telegram_user_id": monitoring.telegram_user_id,
            },
        )

    return event.change_type
