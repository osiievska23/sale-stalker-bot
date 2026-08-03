#!/usr/bin/env python3
"""
Local bot runner — polling mode. Imports the same vo-ss-backend/src handlers used in Lambda.
Points at the local scraper (SCRAPER_BASE_URL=http://localhost:8080 in local/.env.local) —
same code path as production, just talking to the Dockerized scraper instead of a tunnel.

Usage:
    cp local/.env.local.example local/.env.local   # fill in BOT_TOKEN, SCRAPER_AUTH_TOKEN
    docker compose -f local/docker-compose.yml up -d
    python local/runner.py
"""
import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv("local/.env.local")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "vo-ss-backend", "src"))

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
