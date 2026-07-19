#!/usr/bin/env python3
"""
Local bot runner — polling mode. Imports the same src/ handlers used in Lambda.

Usage:
    cp local/.env.local.example local/.env.local   # fill in BOT_TOKEN
    PYTHONPATH=src python local/runner.py
"""
import asyncio
import os
import sys
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv("local/.env.local")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot_handler.handler import dp
from daily_monitor.scrapers import get_scraper
from daily_monitor.scrapers.base import is_safe_url

_scrape_router = Router()


@_scrape_router.message(Command("scrape"))
async def handle_scrape(message: Message) -> None:
    """TMP command: /scrape <url> — will be removed when real create-monitoring flow is built (T26)."""
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2 or not args[1].strip():
        await message.answer("Usage: /scrape <product URL>")
        return

    url = args[1].strip()

    if not is_safe_url(url):
        await message.answer("Invalid or unsafe URL. Please provide a public http/https product URL.")
        return

    sent = await message.answer("⏳ Fetching product data, please wait...")

    try:
        scraper = get_scraper(url)
        product = await scraper.scrape(url)

        price_str = f"{product.price.amount:,} {product.price.currency}" if product.price else "Price not found"
        name = product.product_name or urlparse(url).hostname or url

        def e(text: str) -> str:
            return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        lines = [
            f"<b>{e(name)}</b>",
            f"🏪 Shop: {e(product.shop_name)}",
            f"💰 Price: {e(price_str)}",
            f"📦 Status: {e(product.availability.value)}",
            f'🔗 <a href="{e(url)}">View product</a>',
        ]
        await sent.edit_text("\n".join(lines), parse_mode="HTML")
    except Exception as exc:
        await sent.edit_text(f"❌ Error: {exc}")


dp.include_router(_scrape_router)


async def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN is not set. Copy local/.env.local.example to local/.env.local and fill it in.")

    bot = Bot(token=token)
    print("Bot is running. Send /start, /cancel, or /scrape <url> in Telegram.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
