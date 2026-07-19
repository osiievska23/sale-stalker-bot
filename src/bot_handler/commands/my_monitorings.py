from __future__ import annotations

from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from shared.db import get_item, get_items_for_user, get_monitorings_for_item, get_price_history
from shared.models import AvailabilityStatus

router = Router()

_AVAILABILITY_EMOJI = {
    AvailabilityStatus.IN_STOCK: "✅",
    AvailabilityStatus.OUT_OF_STOCK: "❌",
    AvailabilityStatus.UNKNOWN: "❓",
}

_AVAILABILITY_LABELS = {
    AvailabilityStatus.IN_STOCK: "In Stock",
    AvailabilityStatus.OUT_OF_STOCK: "Out of Stock",
    AvailabilityStatus.UNKNOWN: "Unknown",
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
            InlineKeyboardButton(text="📜 History", callback_data=f"HIST:{item_id}"),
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
        lines.append(f"  {emoji} {_AVAILABILITY_LABELS.get(m.availability_status, m.availability_status.value)}")
        lines.append(f"  🕐 {updated}")
        lines.append("")

    await callback.message.edit_text(
        "\n".join(lines).rstrip(),
        parse_mode="HTML",
        reply_markup=_item_detail_keyboard(item_id),
    )
    await callback.answer()


_CHANGE_EMOJI = {
    "PRICE_DOWN": "📉",
    "PRICE_UP": "📈",
    "OUT_OF_STOCK": "❌",
    "BACK_IN_STOCK": "✅",
}


def _format_history(entries: list) -> str:
    if not entries:
        return "No price changes recorded yet for this item."
    lines: list[str] = ["<b>Price History (last 10 changes)</b>", ""]
    for entry in reversed(entries):
        ts = entry.checked_at_shop_id.split("#")[0]
        try:
            date_str = datetime.fromisoformat(ts).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            date_str = ts
        emoji = _CHANGE_EMOJI.get(entry.change_type, "🔄")
        if entry.change_type in ("PRICE_DOWN", "PRICE_UP") and entry.old_price and entry.new_price:
            detail = f"{entry.old_price.amount} {entry.old_price.currency} → {entry.new_price.amount} {entry.new_price.currency}"
        elif entry.change_type == "BACK_IN_STOCK":
            detail = "back in stock" + (f" at {entry.new_price.amount} {entry.new_price.currency}" if entry.new_price else "")
        elif entry.change_type == "OUT_OF_STOCK":
            detail = "went out of stock"
        else:
            detail = entry.change_type
        lines.append(f"{emoji} <b>{date_str}</b> — {_esc(entry.shop_name)}")
        lines.append(f"   {detail}")
        lines.append("")
    return "\n".join(lines).rstrip()


@router.callback_query(F.data.startswith("HIST:"))
async def handle_history(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("HIST:"):]

    item = get_item(user_id, item_id)
    if item is None:
        await callback.answer("Item not found.", show_alert=True)
        return

    entries = get_price_history(item_id, limit=10)
    text = f"<b>{_esc(item.name)}</b>\n\n" + _format_history(entries)
    back_keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="⬅️ Back", callback_data=f"VIEW:{item_id}"),
    ]])
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=back_keyboard)
    await callback.answer()
