from __future__ import annotations

from aiogram import Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot_handler.commands.check_now import router as check_now_router
from bot_handler.commands.my_monitorings import router as my_monitorings_router
from bot_handler.conversations.add_shop import router as add_shop_router
from bot_handler.conversations.create_monitoring import router as create_monitoring_router
from bot_handler.conversations.delete_monitoring import router as delete_monitoring_router
from bot_handler.conversations.delete_shop import router as delete_shop_router
from bot_handler.conversations.rename_item import router as rename_item_router
from bot_handler.middleware import UserUpsertMiddleware
from shared.db import delete_state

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
