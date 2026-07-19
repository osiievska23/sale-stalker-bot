from __future__ import annotations

from daily_monitor.price_diff import ChangeType, PriceChangeEvent
from shared.telegram_client import send_message


def format_notification(event: PriceChangeEvent, item_name: str) -> str:
    shop_name = event.shop.shop_name

    if event.change_type == ChangeType.PRICE_DOWN:
        old = f"{event.old_price.amount} {event.old_price.currency}"
        new = f"{event.new_price.amount} {event.new_price.currency}"
        diff = event.old_price.amount - event.new_price.amount
        return (
            f"📉 Price dropped for {item_name}!\n"
            f"{shop_name}: {old} → {new} (−{diff} {event.new_price.currency})"
        )
    if event.change_type == ChangeType.PRICE_UP:
        old = f"{event.old_price.amount} {event.old_price.currency}"
        new = f"{event.new_price.amount} {event.new_price.currency}"
        diff = event.new_price.amount - event.old_price.amount
        return (
            f"📈 Price went up for {item_name}!\n"
            f"{shop_name}: {old} → {new} (+{diff} {event.new_price.currency})"
        )
    if event.change_type == ChangeType.OUT_OF_STOCK:
        return f"❌ {item_name} is now out of stock at {shop_name}."
    if event.change_type == ChangeType.BACK_IN_STOCK:
        return f"✅ {item_name} is back in stock at {shop_name}!"
    return ""


async def send_notification(telegram_user_id: str, text: str) -> None:
    await send_message(chat_id=telegram_user_id, text=text)
