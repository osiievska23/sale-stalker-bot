from __future__ import annotations

from monitoring.price_diff import ChangeType, PriceChangeEvent
from shared.telegram_client import send_message


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _shop_link(shop_name: str, product_url: str) -> str:
    return f'<a href="{product_url}">{_esc(shop_name)}</a>'


def format_notification(event: PriceChangeEvent, item_name: str) -> str:
    shop_name = event.shop.shop_name
    product_url = event.shop.product_url
    shop_link = _shop_link(shop_name, product_url)
    esc_name = _esc(item_name)

    if event.change_type == ChangeType.PRICE_DOWN:
        old = f"{event.old_price.amount} {event.old_price.currency}"
        new = f"{event.new_price.amount} {event.new_price.currency}"
        diff = event.old_price.amount - event.new_price.amount
        return (
            f"📉 Price dropped for <b>{esc_name}</b>\n\n"
            f"🏪 {shop_link}\n"
            f"{old} → {new} (−{diff} {event.new_price.currency})"
        )
    if event.change_type == ChangeType.PRICE_UP:
        old = f"{event.old_price.amount} {event.old_price.currency}"
        new = f"{event.new_price.amount} {event.new_price.currency}"
        diff = event.new_price.amount - event.old_price.amount
        return (
            f"📈 Price went up for <b>{esc_name}</b>\n\n"
            f"🏪 {shop_link}\n"
            f"{old} → {new} (+{diff} {event.new_price.currency})"
        )
    if event.change_type == ChangeType.OUT_OF_STOCK:
        return f"❌ <b>{esc_name}</b> is now out of stock at {shop_link}."
    if event.change_type == ChangeType.BACK_IN_STOCK:
        return f"✅ <b>{esc_name}</b> is back in stock at {shop_link}!"
    return ""


def format_no_change_notification(item_name: str) -> str:
    return f"✅ Checked <b>{_esc(item_name)}</b> — no changes."


def format_sweep_summary(shops_checked: int, price_changes_detected: int, issues: int) -> str:
    parts = [f"Checked {shops_checked} shop(s)"]
    parts.append(f"{price_changes_detected} price change(s)" if price_changes_detected else "no price changes")
    if issues:
        parts.append(f"{issues} issue(s)")
    return "✅ Daily monitoring finished. " + ", ".join(parts) + "."


async def send_notification(telegram_user_id: str, text: str) -> None:
    await send_message(chat_id=telegram_user_id, text=text, parse_mode="HTML")
