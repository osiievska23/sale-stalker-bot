from __future__ import annotations

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from shared.db import delete_state, get_item, get_state, put_state, update_item
from shared.models import ConversationState, ConversationStep, Item

router = Router()


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yes, rename", callback_data="CRN:yes"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="CRN:no"),
    ]])


async def _in_awaiting_new_name(message: Message) -> bool:
    state = get_state(str(message.from_user.id))
    return state is not None and state.step == ConversationStep.AWAITING_NEW_NAME


@router.callback_query(F.data.startswith("RN:"))
async def handle_rename_button(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("RN:"):]

    item = get_item(user_id, item_id)
    if item is None:
        await callback.answer("Item not found.", show_alert=True)
        return

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.AWAITING_NEW_NAME,
        context={"item_id": item_id, "old_name": item.name},
    ))
    await callback.message.answer(
        f"Current name: <b>{_esc(item.name)}</b>\n\nSend me the new name for this item.",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(F.text, ~F.text.startswith("/"), _in_awaiting_new_name)
async def handle_new_name_input(message: Message) -> None:
    user_id = str(message.from_user.id)
    state = get_state(user_id)

    new_name = message.text.strip()
    if not new_name:
        await message.answer("Please send a non-empty name.")
        return

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.CONFIRMING_RENAME,
        context={
            "item_id": state.context["item_id"],
            "old_name": state.context["old_name"],
            "new_name": new_name,
        },
    ))
    await message.answer(
        f"Rename <b>{_esc(state.context['old_name'])}</b> to <b>{_esc(new_name)}</b>?",
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(),
    )


@router.callback_query(F.data.in_({"CRN:yes", "CRN:no"}))
async def handle_rename_confirm(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)

    if callback.data == "CRN:no":
        delete_state(user_id)
        await callback.message.edit_text("Rename cancelled.")
        await callback.answer()
        return

    state = get_state(user_id)
    if not state or state.step != ConversationStep.CONFIRMING_RENAME:
        await callback.answer("Session expired. Please start over.", show_alert=True)
        return

    item_id = state.context["item_id"]
    new_name = state.context["new_name"]

    update_item(Item(
        item_id=item_id,
        telegram_user_id=user_id,
        name=new_name,
    ))
    delete_state(user_id)

    await callback.message.edit_text(
        f"✅ Item renamed to <b>{_esc(new_name)}</b>.",
        parse_mode="HTML",
    )
    await callback.answer()
