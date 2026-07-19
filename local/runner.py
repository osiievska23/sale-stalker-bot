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

from dotenv import load_dotenv

load_dotenv("local/.env.local")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from aiogram import Bot

from bot_handler.handler import dp


async def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN is not set. Copy local/.env.local.example to local/.env.local and fill it in.")

    bot = Bot(token=token)
    print("Bot is running. Send /start, /cancel, or paste a product URL in Telegram.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
