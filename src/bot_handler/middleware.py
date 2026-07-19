from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from shared.db import upsert_user
from shared.models import User


class UserUpsertMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is not None:
            upsert_user(User(
                telegram_user_id=str(tg_user.id),
                username=tg_user.username,
                first_name=tg_user.first_name,
            ))
        return await handler(event, data)
