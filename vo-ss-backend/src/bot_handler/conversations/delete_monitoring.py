from __future__ import annotations

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from shared.db import (
    delete_item,
    delete_monitoring,
    delete_state,
    get_item,
    get_monitorings_for_item,
    get_state,
    put_state,
)
from shared.models import ConversationState, ConversationStep

router = Router()


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yes, delete", callback_data="CDM:yes"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="CDM:no"),
    ]])


@router.callback_query(F.data.startswith("DM:"))
async def handle_delete_monitoring_button(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("DM:"):]

    item = get_item(user_id, item_id)
    if item is None:
        await callback.answer("Item not found.", show_alert=True)
        return

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.CONFIRMING_DELETE_MONITORING,
        context={"item_id": item_id, "item_name": item.name},
    ))

    await callback.message.edit_text(
        f"Delete monitoring for <b>{_esc(item.name)}</b>?\n\n"
        "This will remove the item and all tracked shops.",
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.in_({"CDM:yes", "CDM:no"}))
async def handle_delete_monitoring_confirm(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)

    if callback.data == "CDM:no":
        delete_state(user_id)
        await callback.message.edit_text("Monitoring deletion cancelled.")
        await callback.answer()
        return

    state = get_state(user_id)
    if not state or state.step != ConversationStep.CONFIRMING_DELETE_MONITORING:
        await callback.answer("Session expired. Please start over.", show_alert=True)
        return

    item_id = state.context["item_id"]
    item_name = state.context.get("item_name", "")

    for m in get_monitorings_for_item(item_id):
        delete_monitoring(item_id, m.shop_id)

    delete_item(user_id, item_id)
    delete_state(user_id)

    await callback.message.edit_text(
        f"✅ Monitoring for <b>{_esc(item_name)}</b> deleted.",
        parse_mode="HTML",
    )
    await callback.answer()
