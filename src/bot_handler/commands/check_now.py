from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery

from shared.config import settings
from shared.db import get_item, update_item

router = Router()
log = logging.getLogger(__name__)


async def _run_local(item_id: str) -> None:
    from daily_monitor.handler import run_monitor
    try:
        await run_monitor(item_id)
    except Exception:
        log.exception("Background monitor run failed for item_id=%s", item_id)


async def _invoke_lambda(item_id: str, telegram_user_id: str) -> None:
    import boto3

    payload = json.dumps({"mode": "manual", "item_id": item_id, "telegram_user_id": telegram_user_id})
    client = boto3.client("lambda")

    def _call():
        client.invoke(
            FunctionName=settings.DAILY_MONITOR_FUNCTION_NAME,
            InvocationType="Event",
            Payload=payload,
        )

    await asyncio.to_thread(_call)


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

    if settings.AWS_LAMBDA_FUNCTION_NAME == "local":
        asyncio.create_task(_run_local(item_id))
    else:
        await _invoke_lambda(item_id, user_id)
