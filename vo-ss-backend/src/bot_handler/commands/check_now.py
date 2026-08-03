from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery

from monitoring.apply_result import apply_scrape_result
from monitoring.notifier import format_no_change_notification, send_notification
from monitoring.price_diff import ChangeType
from shared.config import settings
from shared.db import get_item, get_monitorings_for_item, update_item, update_monitoring
from shared.kafka_producer import enqueue_retry
from shared.models import AvailabilityStatus
from shared.scraper_client import ScrapeFailedError, ScraperUnavailableError, scrape_url
from shared.scrape_retry_schema import ScrapeRetryMessage

router = Router()
log = logging.getLogger(__name__)


async def _trigger_check(item_id: str, item_name: str) -> None:
    monitorings = get_monitorings_for_item(item_id)
    any_change = False
    any_success = False
    telegram_user_id: str | None = None
    for m in monitorings:
        telegram_user_id = m.telegram_user_id
        try:
            scraped = await scrape_url(m.product_url)
            change_type = await apply_scrape_result(m, item_name, scraped)
            any_success = True
            if change_type != ChangeType.NO_CHANGE:
                any_change = True
        except ScrapeFailedError:
            update_monitoring(m.model_copy(update={"availability_status": AvailabilityStatus.UNKNOWN}))
        except ScraperUnavailableError:
            await enqueue_retry(ScrapeRetryMessage.from_monitoring(m, item_name, reason="manual_check"))
        except Exception:
            log.exception(
                "check_now_failed",
                extra={"action": "check_now_failed", "item_id": item_id, "shop_id": m.shop_id},
            )

    if any_success and not any_change and telegram_user_id is not None:
        await send_notification(telegram_user_id, format_no_change_notification(item_name))


@router.callback_query(F.data.startswith("CN:"))
async def handle_check_now(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("CN:"):]

    item = get_item(user_id, item_id)
    if item is None:
        await callback.answer("Item not found.", show_alert=True)
        return

    if item.last_manual_check_at is not None:
        last_check = item.last_manual_check_at
        if last_check.tzinfo is None:
            last_check = last_check.replace(tzinfo=timezone.utc)
        elapsed = datetime.now(timezone.utc) - last_check
        cooldown = timedelta(minutes=settings.MANUAL_CHECK_COOLDOWN_MINUTES)
        if elapsed < cooldown:
            remaining_mins = int((cooldown - elapsed).total_seconds() / 60) + 1
            minute_word = "minute" if remaining_mins == 1 else "minutes"
            await callback.answer(
                f"Please wait {remaining_mins} more {minute_word} before checking this item again.",
                show_alert=True,
            )
            return

    update_item(item.model_copy(update={"last_manual_check_at": datetime.now(timezone.utc)}))

    await callback.answer()
    await callback.message.answer(f"⏳ Checking {item.name}... I'll notify you when done.")

    asyncio.create_task(_trigger_check(item_id, item.name))
