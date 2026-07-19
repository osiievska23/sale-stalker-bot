import asyncio
import ipaddress
import os
import socket
from urllib.parse import urlparse

from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message

from scripts.scrape_playwright import scrape

router = Router()


def is_safe_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        if not parsed.hostname:
            return False
        for _, _, _, _, addr in socket.getaddrinfo(parsed.hostname, None):
            ip = ipaddress.ip_address(addr[0])
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                return False
        return True
    except Exception:
        return False


def _format_price(price: str | None) -> str:
    if price is None:
        return "Price not found"
    try:
        return f"{float(price):,.0f} UAH"
    except ValueError:
        return price


@router.message(Command("check"))
async def handle_check(message: Message) -> None:
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2 or not args[1].strip():
        await message.answer("Usage: /check <product URL>")
        return

    url = args[1].strip()

    if not is_safe_url(url):
        await message.answer("Invalid or unsafe URL. Please provide a public http/https product URL.")
        return

    sent = await message.answer("⏳ Fetching product data, please wait...")

    hostname = urlparse(url).hostname or url
    target = {"label": hostname, "url": url, "stock_selector": None}

    result = await scrape(target)

    name = result.get("name") or hostname
    price_str = _format_price(result.get("price"))
    price_via = result.get("price_via")
    method = result.get("method", "—")
    note = result.get("note", "")

    price_line = price_str
    if price_via:
        price_line += f" (via {price_via})"

    def e(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    lines = [
        f"<b>{e(name)}</b>",
        f"🏪 Shop: {e(hostname)}",
        f"💰 Price: {e(price_line)}",
        f"🔍 Method: {e(method)}",
        f'🔗 <a href="{e(url)}">View product</a>',
    ]
    if note:
        lines.append(f"⚠️ Note: {e(note)}")

    await sent.edit_text("\n".join(lines), parse_mode="HTML")


async def main() -> None:
    load_dotenv()
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN environment variable is not set")

    bot = Bot(token=token)
    dp = Dispatcher()
    dp.include_router(router)

    print("Bot is running. Send /check <url> in Telegram.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
