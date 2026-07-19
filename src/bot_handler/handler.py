from __future__ import annotations

from aiogram import Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot_handler.conversations.create_monitoring import router as create_monitoring_router
from bot_handler.middleware import UserUpsertMiddleware
from shared.db import delete_state

router = Router()
dp = Dispatcher()
dp.update.outer_middleware(UserUpsertMiddleware())
dp.include_router(router)
dp.include_router(create_monitoring_router)


@router.message(Command("start"))
async def handle_start(message: Message) -> None:
    user_id = str(message.from_user.id)
    delete_state(user_id)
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
    await message.answer("Action cancelled. You're back to the main menu.")
