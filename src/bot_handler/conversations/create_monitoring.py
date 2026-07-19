from __future__ import annotations

import re
import uuid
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
    create_item,
    create_monitoring,
    delete_state,
    get_all_monitorings_for_user,
    get_items_for_user,
    get_or_create_shop_by_domain,
    get_state,
    put_state,
)
from shared.models import (
    AvailabilityStatus,
    ConversationState,
    ConversationStep,
    Item,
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


def _is_url(text: str) -> bool:
    return bool(_URL_RE.match(text.strip()))


def _extract_urls(text: str) -> list[str]:
    return _URL_RE.findall(text)


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yes, monitor", callback_data="CM:yes"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="CM:no"),
    ]])


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _names_match(item_name: str, product_name: str) -> bool:
    if not product_name.strip():
        return False
    a = item_name.lower().strip()
    b = product_name.lower().strip()
    return a in b or b in a


@router.message(F.text, ~F.text.startswith("/"))
async def handle_text(message: Message) -> None:
    user_id = str(message.from_user.id)
    state = get_state(user_id)
    step = state.step if state else ConversationStep.IDLE

    if step == ConversationStep.IDLE:
        text = message.text.strip()
        if _is_url(text):
            await _handle_url_in_idle(message, user_id, text)
            return
        await _start_name_flow(message, user_id, text)

    elif step == ConversationStep.AWAITING_SHOP_URLS:
        await _handle_shop_urls(message, user_id, state)

    elif step == ConversationStep.AWAITING_EXISTING_ITEM_ACTION:
        await message.answer("Please use the buttons above to choose an option.")

    elif step == ConversationStep.CONFIRMING_CREATE:
        await message.answer("Please use the buttons above to confirm or cancel.")


async def _start_name_flow(message: Message, user_id: str, item_name: str) -> None:
    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.AWAITING_SHOP_URLS,
        context={"item_name": item_name},
    ))
    await message.answer(
        f"Got it! Now send me the product URL(s) where you want to monitor "
        f"<b>{_esc(item_name)}</b>.\n\nYou can send multiple URLs, one per line.",
        parse_mode="HTML",
    )


async def _handle_url_in_idle(message: Message, user_id: str, url: str) -> None:
    if not is_safe_url(url):
        await message.answer("Invalid or unsafe URL. Please provide a public http/https product URL.")
        return

    all_monitorings = get_all_monitorings_for_user(user_id)
    if any(mon_url == url for _, _, mon_url in all_monitorings):
        await message.answer("You're already monitoring this URL.")
        return

    sent = await message.answer("⏳ Fetching product data, please wait...")

    try:
        scraper = get_scraper(url)
        product = await scraper.scrape(url)
    except Exception as exc:
        await sent.edit_text(f"❌ Failed to fetch product data: {exc}")
        return

    shop_data = {
        "url": url,
        "shop_name": product.shop_name,
        "product_name": product.product_name,
        "price_amount": str(product.price.amount) if product.price else None,
        "price_currency": product.price.currency if product.price else "UAH",
        "availability": product.availability.value,
    }
    product_name = product.product_name or ""

    items = get_items_for_user(user_id)
    matching = [item for item in items if _names_match(item.name, product_name)]

    price_str = (
        f"{shop_data['price_amount']} {shop_data['price_currency']}"
        if shop_data["price_amount"]
        else "Price not available"
    )

    if matching:
        put_state(ConversationState(
            telegram_user_id=user_id,
            step=ConversationStep.AWAITING_EXISTING_ITEM_ACTION,
            context={"scraped": shop_data},
        ))

        buttons = [
            [InlineKeyboardButton(
                text=f"Add to '{_esc(item.name)}'",
                callback_data=f"CM:merge:{item.item_id}",
            )]
            for item in matching
        ]
        buttons.append([InlineKeyboardButton(text="✨ Create new monitoring", callback_data="CM:new")])

        info_lines = [
            f"🏪 <b>{_esc(shop_data['shop_name'])}</b>",
            f"  💰 {_esc(price_str)}",
            f"  📦 {_AVAILABILITY_LABELS.get(shop_data['availability'], shop_data['availability'])}",
            "",
            "Where would you like to track this product?",
        ]
        await sent.edit_text(
            "\n".join(info_lines),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
    else:
        item_name = product_name or "New Product"
        put_state(ConversationState(
            telegram_user_id=user_id,
            step=ConversationStep.CONFIRMING_CREATE,
            context={"item_name": item_name, "shops": [shop_data]},
        ))

        lines = [
            f"<b>New monitoring: {_esc(item_name)}</b>",
            "",
            f"🏪 <b>{_esc(shop_data['shop_name'])}</b>",
            f"  💰 {_esc(price_str)}",
            f"  📦 {_AVAILABILITY_LABELS.get(shop_data['availability'], shop_data['availability'])}",
            "",
            "Start monitoring?",
        ]
        await sent.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=_confirm_keyboard())


@router.callback_query(F.data.func(lambda d: d == "CM:new" or d.startswith("CM:merge:")))
async def handle_existing_item_action(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    state = get_state(user_id)

    if not state or state.step != ConversationStep.AWAITING_EXISTING_ITEM_ACTION:
        await callback.answer("Session expired. Please start over.")
        return

    scraped = state.context.get("scraped", {})

    if callback.data == "CM:new":
        item_name = scraped.get("product_name") or "New Product"
        put_state(ConversationState(
            telegram_user_id=user_id,
            step=ConversationStep.CONFIRMING_CREATE,
            context={"item_name": item_name, "shops": [scraped]},
        ))
        price_str = (
            f"{scraped.get('price_amount')} {scraped.get('price_currency')}"
            if scraped.get("price_amount")
            else "Price not available"
        )
        avail = scraped.get("availability", "UNKNOWN")
        lines = [
            f"<b>New monitoring: {_esc(item_name)}</b>",
            "",
            f"🏪 <b>{_esc(scraped.get('shop_name', ''))}</b>",
            f"  💰 {_esc(price_str)}",
            f"  📦 {_AVAILABILITY_LABELS.get(avail, avail)}",
            "",
            "Start monitoring?",
        ]
        await callback.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=_confirm_keyboard())
    else:
        item_id = callback.data[len("CM:merge:"):]
        now = datetime.now(timezone.utc)
        price = None
        if scraped.get("price_amount"):
            price = Price(amount=scraped["price_amount"], currency=scraped.get("price_currency", "UAH"))
        domain = _domain(scraped["url"])
        shop_id = get_or_create_shop_by_domain(domain, scraped.get("shop_name", ""))
        create_monitoring(Monitoring(
            shop_id=shop_id,
            item_id=item_id,
            telegram_user_id=user_id,
            shop_name=scraped.get("shop_name", ""),
            product_url=scraped["url"],
            current_price=price,
            availability_status=AvailabilityStatus(scraped.get("availability", "UNKNOWN")),
            created_at=now,
            updated_at=now,
        ))
        delete_state(user_id)
        await callback.message.edit_text("✅ Shop added to your existing monitoring!", parse_mode="HTML")

    await callback.answer()


async def _handle_shop_urls(
    message: Message, user_id: str, state: ConversationState
) -> None:
    text = message.text or ""
    urls = _extract_urls(text)

    if not urls:
        await message.answer("Please send at least one valid https:// URL.")
        return

    invalid = [u for u in urls if not is_safe_url(u)]
    if invalid:
        await message.answer(
            "Some URLs are invalid or unsafe:\n" + "\n".join(invalid) +
            "\n\nPlease send only public http/https product URLs."
        )
        return

    sent = await message.answer(f"⏳ Scraping {len(urls)} URL(s), please wait...")

    shops_data: list[dict] = []
    for url in urls:
        try:
            scraper = get_scraper(url)
            product = await scraper.scrape(url)
            shops_data.append({
                "url": url,
                "shop_name": product.shop_name,
                "product_name": product.product_name,
                "price_amount": str(product.price.amount) if product.price else None,
                "price_currency": product.price.currency if product.price else "UAH",
                "availability": product.availability.value,
            })
        except Exception as exc:
            await sent.edit_text(f"❌ Failed to scrape {url}: {exc}")
            return

    item_name = state.context.get("item_name", "")
    put_state(ConversationState(
        telegram_user_id=user_id,
        step=ConversationStep.CONFIRMING_CREATE,
        context={"item_name": item_name, "shops": shops_data},
    ))

    lines = [f"<b>New monitoring: {_esc(item_name)}</b>", ""]
    for s in shops_data:
        price_str = (
            f"{s['price_amount']} {s['price_currency']}"
            if s["price_amount"]
            else "Price not available"
        )
        lines.append(f"🏪 <b>{_esc(s['shop_name'])}</b>")
        lines.append(f"  💰 {_esc(price_str)}")
        lines.append(f"  📦 {_AVAILABILITY_LABELS.get(s['availability'], s['availability'])}")
        lines.append("")
    lines.append("Start monitoring?")

    await sent.edit_text(
        "\n".join(lines), parse_mode="HTML", reply_markup=_confirm_keyboard()
    )


@router.callback_query(F.data.in_({"CM:yes", "CM:no"}))
async def handle_confirm_callback(callback: CallbackQuery) -> None:
    user_id = str(callback.from_user.id)
    state = get_state(user_id)

    if not state or state.step != ConversationStep.CONFIRMING_CREATE:
        await callback.answer("Session expired. Please start over.")
        return

    if callback.data == "CM:no":
        delete_state(user_id)
        await callback.message.edit_text("Monitoring creation cancelled.")
        await callback.answer()
        return

    item_name = state.context.get("item_name", "")
    shops_data: list[dict] = state.context.get("shops", [])

    item_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    create_item(Item(
        item_id=item_id,
        telegram_user_id=user_id,
        name=item_name,
        created_at=now,
        updated_at=now,
    ))

    for s in shops_data:
        price = None
        if s.get("price_amount"):
            price = Price(amount=s["price_amount"], currency=s.get("price_currency", "UAH"))
        domain = _domain(s["url"])
        shop_id = get_or_create_shop_by_domain(domain, s["shop_name"])
        create_monitoring(Monitoring(
            shop_id=shop_id,
            item_id=item_id,
            telegram_user_id=user_id,
            shop_name=s["shop_name"],
            product_url=s["url"],
            current_price=price,
            availability_status=AvailabilityStatus(s.get("availability", "UNKNOWN")),
            created_at=now,
            updated_at=now,
        ))

    delete_state(user_id)

    shop_count = len(shops_data)
    shop_word = "shop" if shop_count == 1 else "shops"
    await callback.message.edit_text(
        f"✅ Now monitoring <b>{_esc(item_name)}</b> across {shop_count} {shop_word}!",
        parse_mode="HTML",
    )
    await callback.answer()
