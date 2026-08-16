from __future__ import annotations

import asyncio
import base64
import json
import logging

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message, Update

from bot_handler.commands.check_now import router as check_now_router
from bot_handler.commands.my_monitorings import router as my_monitorings_router
from bot_handler.conversations.add_shop import router as add_shop_router
from bot_handler.conversations.create_monitoring import router as create_monitoring_router
from bot_handler.conversations.delete_monitoring import router as delete_monitoring_router
from bot_handler.conversations.delete_shop import router as delete_shop_router
from bot_handler.conversations.rename_item import router as rename_item_router
from bot_handler.middleware import UserUpsertMiddleware
from shared.config import get_bot_token, get_webhook_secret_token
from shared.db import delete_state
from shared.log import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

router = Router()
dp = Dispatcher()
dp.update.outer_middleware(UserUpsertMiddleware())
dp.include_router(router)
dp.include_router(check_now_router)
dp.include_router(add_shop_router)
dp.include_router(delete_shop_router)
dp.include_router(rename_item_router)
dp.include_router(delete_monitoring_router)
dp.include_router(create_monitoring_router)
dp.include_router(my_monitorings_router)


@router.message(Command("start"))
async def handle_start(message: Message) -> None:
    user_id = str(message.from_user.id)
    delete_state(user_id)
    logger.info("start_command", extra={"action": "start_command", "telegram_user_id": user_id})
    name = message.from_user.first_name or "there"
    await message.answer(
        f"👋 Hi, {name}! I monitor product prices for you.\n\n"
        "Send me an item name or a product URL to start monitoring.\n"
        "Use /cancel to stop the current action at any time."
    )


@router.message(Command("cancel"))
async def handle_cancel(message: Message) -> None:
    user_id = str(message.from_user.id)
    delete_state(user_id)
    logger.info("cancel_command", extra={"action": "cancel_command", "telegram_user_id": user_id})
    await message.answer("Action cancelled. You're back to the main menu.")


def lambda_handler(event: dict, context: object) -> dict:
    headers = event.get("headers", {})
    secret = headers.get("x-telegram-bot-api-secret-token", "")
    if not secret or secret != get_webhook_secret_token():
        return {"statusCode": 401}

    body: str = event.get("body", "")
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()

    update_data = json.loads(body)

    async def _process() -> None:
        bot = Bot(token=get_bot_token())
        try:
            update = Update.model_validate(update_data)
            await dp.feed_update(bot, update)
        finally:
            await bot.session.close()

    asyncio.run(_process())
    return {"statusCode": 200}
