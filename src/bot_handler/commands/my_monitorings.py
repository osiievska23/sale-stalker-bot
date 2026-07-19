from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from daily_monitor.handler import run_monitor
from shared.config import settings
from shared.db import get_item, get_items_for_user, get_monitorings_for_item, update_item
from shared.models import AvailabilityStatus

router = Router()

_AVAILABILITY_EMOJI = {
    AvailabilityStatus.IN_STOCK: "✅",
    AvailabilityStatus.OUT_OF_STOCK: "❌",
    AvailabilityStatus.UNKNOWN: "❓",
}


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _item_list_keyboard(items) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=item.name, callback_data=f"VIEW:{item.item_id}")]
        for item in items
    ])


def _item_detail_keyboard(item_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Add Shop", callback_data=f"AS:{item_id}"),
            InlineKeyboardButton(text="Delete Shop", callback_data=f"DS:{item_id}"),
        ],
        [
            InlineKeyboardButton(text="Rename", callback_data=f"RN:{item_id}"),
            InlineKeyboardButton(text="Check Now", callback_data=f"CN:{item_id}"),
        ],
        [
            InlineKeyboardButton(text="Delete Monitoring", callback_data=f"DM:{item_id}"),
        ],
    ])


@router.message(Command("my_monitorings"))
async def handle_my_monitorings(message: Message) -> None:
    user_id = str(message.from_user.id)
    items = get_items_for_user(user_id)
    if not items:
        await message.answer("No monitorings yet. Send me a product name or URL to start!")
        return
    await message.answer("Your monitored items:", reply_markup=_item_list_keyboard(items))


@router.callback_query(F.data.startswith("VIEW:"))
async def handle_view_item(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("VIEW:"):]

    item = get_item(user_id, item_id)
    if item is None:
        await callback.answer("Item not found.", show_alert=True)
        return

    monitorings = get_monitorings_for_item(item_id)

    lines: list[str] = [f"<b>{_esc(item.name)}</b>", ""]
    for m in monitorings:
        price_str = (
            f"{m.current_price.amount} {m.current_price.currency}"
            if m.current_price
            else "Price not available"
        )
        emoji = _AVAILABILITY_EMOJI.get(m.availability_status, "❓")
        updated = m.updated_at.strftime("%Y-%m-%d %H:%M") if m.updated_at else "—"
        lines.append(f'🏪 <b><a href="{m.product_url}">{_esc(m.shop_name)}</a></b>')
        lines.append(f"  💰 {_esc(price_str)}")
        lines.append(f"  {emoji} {m.availability_status.value}")
        lines.append(f"  🕐 {updated}")
        lines.append("")

    await callback.message.edit_text(
        "\n".join(lines).rstrip(),
        parse_mode="HTML",
        reply_markup=_item_detail_keyboard(item_id),
    )
    await callback.answer()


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
            await callback.answer(
                f"Please wait {remaining_mins} more minute(s) before checking again.",
                show_alert=True,
            )
            return

    await callback.answer()
    status_msg = await callback.message.answer("⏳ Checking prices, please wait...")

    stats = await run_monitor(item_id)
    update_item(item.model_copy(update={"last_manual_check_at": datetime.now(timezone.utc)}))

    if stats.price_changes_detected:
        result = f"✅ Done! Found {stats.price_changes_detected} price change(s) — see notifications above."
    elif stats.scrape_errors and stats.shops_checked == 0:
        result = f"⚠️ Could not reach any shops ({stats.scrape_errors} error(s))."
    elif stats.scrape_errors:
        result = f"✅ Done. No changes. ⚠️ {stats.scrape_errors} shop(s) failed to scrape."
    else:
        result = f"✅ Done. No price changes across {stats.shops_checked} shop(s)."

    await status_msg.edit_text(result)
