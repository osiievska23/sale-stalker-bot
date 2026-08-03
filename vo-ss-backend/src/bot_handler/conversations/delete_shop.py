from __future__ import annotations

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from shared.db import (
    delete_monitoring,
    delete_state,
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
        InlineKeyboardButton(text="✅ Yes, delete", callback_data="CDS:yes"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="CDS:no"),
    ]])


@router.callback_query(F.data.startswith("DS:"))
async def handle_delete_shop_button(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("DS:"):]

    monitorings = get_monitorings_for_item(item_id)
    if not monitorings:
        await callback.answer("No shops found for this item.", show_alert=True)
        return

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.CONFIRMING_DELETE_SHOP,
        context={"item_id": item_id},
    ))

    buttons = [
        [InlineKeyboardButton(text=m.shop_name, callback_data=f"DSS:{m.shop_id}")]
        for m in monitorings
    ]
    buttons.append([InlineKeyboardButton(text="❌ Cancel", callback_data="CDS:no")])

    await callback.message.edit_text(
        "Which shop do you want to remove?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("DSS:"))
async def handle_shop_selection(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    shop_id = callback.data[len("DSS:"):]

    state = get_state(user_id)
    if not state or state.step != ConversationStep.CONFIRMING_DELETE_SHOP:
        await callback.answer("Session expired. Please start over.", show_alert=True)
        return

    item_id = state.context["item_id"]
    monitorings = get_monitorings_for_item(item_id)
    monitoring = next((m for m in monitorings if m.shop_id == shop_id), None)
    if monitoring is None:
        await callback.answer("Shop not found.", show_alert=True)
        return

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.CONFIRMING_DELETE_SHOP,
        context={"item_id": item_id, "shop_id": shop_id, "shop_name": monitoring.shop_name},
    ))

    await callback.message.edit_text(
        f"Delete shop <b>{_esc(monitoring.shop_name)}</b>?\n\n"
        "This will stop price tracking for this shop.",
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.in_({"CDS:yes", "CDS:no"}))
async def handle_delete_shop_confirm(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    state = get_state(user_id)

    if callback.data == "CDS:no":
        delete_state(user_id)
        await callback.message.edit_text("Shop deletion cancelled.")
        await callback.answer()
        return

    if not state or state.step != ConversationStep.CONFIRMING_DELETE_SHOP:
        await callback.answer("Session expired. Please start over.", show_alert=True)
        return

    item_id = state.context.get("item_id")
    shop_id = state.context.get("shop_id")
    shop_name = state.context.get("shop_name", "")

    if not item_id or not shop_id:
        await callback.answer("Session data incomplete. Please start over.", show_alert=True)
        delete_state(user_id)
        return

    delete_monitoring(item_id, shop_id)
    delete_state(user_id)

    await callback.message.edit_text(
        f"✅ Shop <b>{_esc(shop_name)}</b> removed.",
        parse_mode="HTML",
    )
    await callback.answer()
