from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from aiogram import Bot, Dispatcher, Router
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage
from aiogram.types import Chat, Message, Update, User as TgUser

from bot_handler.middleware import UserUpsertMiddleware
from shared.models import User


class _MockSession(BaseSession):
    async def close(self) -> None:
        pass

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            chat_id = int(method.chat_id) if isinstance(method.chat_id, str) else method.chat_id
            return Message(
                message_id=999,
                chat=Chat(id=chat_id, type="private"),
                date=datetime.now(timezone.utc),
                text=method.text,
            )
        return None

    async def stream_content(self, url, headers, timeout, chunk_size):
        pass


@pytest.fixture
def bot():
    return Bot(token="1234567890:AABBCCDDEEFFaabbccddeeff-1234567890", session=_MockSession())


@pytest.fixture
def test_dp():
    router = Router()

    @router.message()
    async def noop(message: Message) -> None:
        pass

    dispatcher = Dispatcher()
    dispatcher.update.outer_middleware(UserUpsertMiddleware())
    dispatcher.include_router(router)
    return dispatcher


def _make_update(
    text: str = "hello",
    user_id: int = 42,
    username: str | None = "alice",
    first_name: str = "Alice",
    update_id: int = 1,
) -> Update:
    tg_user = TgUser(id=user_id, is_bot=False, first_name=first_name, username=username)
    chat = Chat(id=user_id, type="private")
    message = Message(
        message_id=1,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text=text,
    )
    return Update(update_id=update_id, message=message)


class TestUserUpsertMiddleware:
    async def test_calls_upsert_exactly_once_per_update(self, bot, test_dp):
        update = _make_update()
        with patch("bot_handler.middleware.upsert_user") as mock_upsert:
            await test_dp.feed_update(bot, update)
        mock_upsert.assert_called_once()

    async def test_passes_correct_telegram_user_id(self, bot, test_dp):
        update = _make_update(user_id=99)
        with patch("bot_handler.middleware.upsert_user") as mock_upsert:
            await test_dp.feed_update(bot, update)
        called_user: User = mock_upsert.call_args[0][0]
        assert called_user.telegram_user_id == "99"

    async def test_passes_correct_username(self, bot, test_dp):
        update = _make_update(username="bob")
        with patch("bot_handler.middleware.upsert_user") as mock_upsert:
            await test_dp.feed_update(bot, update)
        called_user: User = mock_upsert.call_args[0][0]
        assert called_user.username == "bob"

    async def test_passes_correct_first_name(self, bot, test_dp):
        update = _make_update(first_name="Bob")
        with patch("bot_handler.middleware.upsert_user") as mock_upsert:
            await test_dp.feed_update(bot, update)
        called_user: User = mock_upsert.call_args[0][0]
        assert called_user.first_name == "Bob"

    async def test_passes_none_username_when_absent(self, bot, test_dp):
        update = _make_update(username=None)
        with patch("bot_handler.middleware.upsert_user") as mock_upsert:
            await test_dp.feed_update(bot, update)
        called_user: User = mock_upsert.call_args[0][0]
        assert called_user.username is None

    async def test_skips_upsert_when_no_event_from_user(self):
        middleware = UserUpsertMiddleware()

        async def dummy_handler(event, data):
            return None

        with patch("bot_handler.middleware.upsert_user") as mock_upsert:
            # data dict with no event_from_user key simulates updates without a sender
            await middleware(dummy_handler, object(), {})

        mock_upsert.assert_not_called()
