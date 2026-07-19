from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from daily_monitor.scrapers import get_scraper
from daily_monitor.scrapers.base import is_safe_url
from shared.db import (
    create_monitoring,
    delete_state,
    get_or_create_shop_by_domain,
    get_state,
    put_state,
)
from shared.models import (
    AvailabilityStatus,
    ConversationState,
    ConversationStep,
    Monitoring,
    Price,
)

router = Router()

_URL_RE = re.compile(r"https?://\S+", re.I)

_AVAILABILITY_LABELS = {
    "IN_STOCK": "In Stock",
    "OUT_OF_STOCK": "Out of Stock",
    "UNKNOWN": "Unknown",
}


def _domain(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yes, add shop", callback_data="CAS:yes"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="CAS:no"),
    ]])


async def _in_awaiting_new_shop_url(message: Message) -> bool:
    state = get_state(str(message.from_user.id))
    return state is not None and state.step == ConversationStep.AWAITING_NEW_SHOP_URL


@router.callback_query(F.data.startswith("AS:"))
async def handle_add_shop_button(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    item_id = callback.data[len("AS:"):]

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.AWAITING_NEW_SHOP_URL,
        context={"item_id": item_id},
    ))
    await callback.message.answer(
        "Send me the URL of the new shop you want to track for this item."
    )
    await callback.answer()


@router.message(F.text, ~F.text.startswith("/"), _in_awaiting_new_shop_url)
async def handle_add_shop_url(message: Message) -> None:
    user_id = str(message.from_user.id)
    state = get_state(user_id)

    url = message.text.strip()
    if not _URL_RE.match(url) or not is_safe_url(url):
        await message.answer("Please send a valid public https:// URL.")
        return

    sent = await message.answer("⏳ Fetching shop data, please wait...")

    try:
        scraper = get_scraper(url)
        product = await scraper.scrape(url)
    except Exception as exc:
        await sent.edit_text(f"❌ Failed to fetch shop data: {exc}")
        return

    shop_data = {
        "url": url,
        "shop_name": product.shop_name,
        "price_amount": str(product.price.amount) if product.price else None,
        "price_currency": product.price.currency if product.price else "UAH",
        "availability": product.availability.value,
    }

    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.CONFIRMING_ADD_SHOP,
        context={"item_id": state.context["item_id"], "shop": shop_data},
    ))

    price_str = (
        f"{shop_data['price_amount']} {shop_data['price_currency']}"
        if shop_data["price_amount"]
        else "Price not available"
    )
    avail = shop_data["availability"]
    lines = [
        f"🏪 <b>{_esc(shop_data['shop_name'])}</b>",
        f"  💰 {_esc(price_str)}",
        f"  📦 {_AVAILABILITY_LABELS.get(avail, avail)}",
        "",
        "Add this shop to your monitoring?",
    ]
    await sent.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=_confirm_keyboard())


@router.callback_query(F.data.in_({"CAS:yes", "CAS:no"}))
async def handle_add_shop_confirm(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    state = get_state(user_id)

    if not state or state.step != ConversationStep.CONFIRMING_ADD_SHOP:
        await callback.answer("Session expired. Please start over.", show_alert=True)
        return

    if callback.data == "CAS:no":
        delete_state(user_id)
        await callback.message.edit_text("Shop addition cancelled.")
        await callback.answer()
        return

    item_id = state.context["item_id"]
    shop_data = state.context["shop"]

    now = datetime.now(timezone.utc)
    price = None
    if shop_data.get("price_amount"):
        price = Price(amount=shop_data["price_amount"], currency=shop_data.get("price_currency", "UAH"))

    domain = _domain(shop_data["url"])
    shop_id = get_or_create_shop_by_domain(domain, shop_data["shop_name"])

    create_monitoring(Monitoring(
        shop_id=shop_id,
        item_id=item_id,
        telegram_user_id=user_id,
        shop_name=shop_data["shop_name"],
        product_url=shop_data["url"],
        current_price=price,
        availability_status=AvailabilityStatus(shop_data.get("availability", "UNKNOWN")),
        created_at=now,
        updated_at=now,
    ))

    delete_state(user_id)
    await callback.message.edit_text(
        f"✅ Shop <b>{_esc(shop_data['shop_name'])}</b> added successfully!",
        parse_mode="HTML",
    )
    await callback.answer()
