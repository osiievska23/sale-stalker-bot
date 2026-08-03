from __future__ import annotations

from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import (
    CallbackQuery,
    Chat,
    Message,
    Update,
    User as TgUser,
)

from bot_handler.handler import dp
from shared.db import create_item, get_item, get_state
from shared.models import ConversationStep, Item

_USER_ID = 333
_USER_STR = "333"
_ITEM_ID = "item-rename-test"
_OLD_NAME = "PlayStation 5"


class _MockSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list = []
        self._counter = 0

    async def close(self) -> None:
        pass

    async def make_request(self, bot, method, timeout=None):
        self.sent.append(method)
        self._counter += 1
        if isinstance(method, SendMessage):
            chat_id = int(method.chat_id) if isinstance(method.chat_id, str) else method.chat_id
            msg = Message(
                message_id=self._counter,
                chat=Chat(id=chat_id, type="private"),
                date=datetime.now(timezone.utc),
                text=method.text,
            )
            msg.as_(bot)
            return msg
        if isinstance(method, EditMessageText):
            chat_id = int(method.chat_id) if isinstance(method.chat_id, str) else method.chat_id
            msg = Message(
                message_id=method.message_id or 1,
                chat=Chat(id=chat_id, type="private"),
                date=datetime.now(timezone.utc),
                text=method.text,
            )
            msg.as_(bot)
            return msg
        if isinstance(method, AnswerCallbackQuery):
            return True
        return None

    async def stream_content(self, url, headers, timeout, chunk_size):
        pass


@pytest.fixture(autouse=True)
def aws_credentials(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "test")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "test")
    monkeypatch.delenv("DYNAMODB_ENDPOINT", raising=False)
    monkeypatch.delenv("DYNAMODB_TABLE_PREFIX", raising=False)


@pytest.fixture
def tables():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        ddb.create_table(
            TableName="users",
            AttributeDefinitions=[{"AttributeName": "telegram_user_id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "telegram_user_id", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="conversation_state",
            AttributeDefinitions=[{"AttributeName": "telegram_user_id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "telegram_user_id", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="items",
            AttributeDefinitions=[
                {"AttributeName": "telegram_user_id", "AttributeType": "S"},
                {"AttributeName": "item_id", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "telegram_user_id", "KeyType": "HASH"},
                {"AttributeName": "item_id", "KeyType": "RANGE"},
            ],
            BillingMode="PAY_PER_REQUEST",
            GlobalSecondaryIndexes=[{
                "IndexName": "GSI1-item_id",
                "KeySchema": [{"AttributeName": "item_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }],
        )
        ddb.create_table(
            TableName="monitorings",
            AttributeDefinitions=[
                {"AttributeName": "item_id", "AttributeType": "S"},
                {"AttributeName": "shop_id", "AttributeType": "S"},
                {"AttributeName": "telegram_user_id", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "item_id", "KeyType": "HASH"},
                {"AttributeName": "shop_id", "KeyType": "RANGE"},
            ],
            GlobalSecondaryIndexes=[{
                "IndexName": "GSI-telegram_user_id",
                "KeySchema": [{"AttributeName": "telegram_user_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="shops",
            AttributeDefinitions=[{"AttributeName": "domain", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "domain", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield ddb


@pytest.fixture
def bot_session():
    sess = _MockSession()
    bot = Bot(token="1234567890:AABBCCDDEEFFaabbccddeeff-1234567890", session=sess)
    return bot, sess


@pytest.fixture
def item(tables):
    now = datetime.now(timezone.utc)
    it = Item(
        item_id=_ITEM_ID,
        telegram_user_id=_USER_STR,
        name=_OLD_NAME,
        created_at=now,
        updated_at=now,
    )
    create_item(it)
    return it


def _cb_update(data: str, user_id: int = _USER_ID, message_id: int = 100) -> Update:
    tg_user = TgUser(id=user_id, is_bot=False, first_name="Test")
    chat = Chat(id=user_id, type="private")
    msg = Message(
        message_id=message_id,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text="Previous message",
    )
    cb = CallbackQuery(
        id="cb_test",
        from_user=tg_user,
        message=msg,
        data=data,
        chat_instance="test_chat_instance",
    )
    return Update(update_id=1, callback_query=cb)


def _msg_update(text: str, user_id: int = _USER_ID) -> Update:
    tg_user = TgUser(id=user_id, is_bot=False, first_name="Test")
    chat = Chat(id=user_id, type="private")
    message = Message(
        message_id=2,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text=text,
    )
    return Update(update_id=2, message=message)


class TestRenameButton:
    async def test_sets_state_to_awaiting_new_name(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"RN:{_ITEM_ID}"))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.AWAITING_NEW_NAME

    async def test_saves_item_id_and_old_name_in_context(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"RN:{_ITEM_ID}"))

        state = get_state(_USER_STR)
        assert state.context["item_id"] == _ITEM_ID
        assert state.context["old_name"] == _OLD_NAME

    async def test_sends_name_prompt(self, tables, item, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"RN:{_ITEM_ID}"))

        send_calls = [m for m in sess.sent if isinstance(m, SendMessage)]
        assert len(send_calls) == 1
        assert _OLD_NAME in send_calls[0].text


class TestNewNameInput:
    async def _setup(self, bot):
        await dp.feed_update(bot, _cb_update(f"RN:{_ITEM_ID}"))

    async def test_transitions_to_confirming_rename(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _msg_update("Xbox Series X"))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.CONFIRMING_RENAME

    async def test_context_contains_new_name(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _msg_update("Xbox Series X"))

        state = get_state(_USER_STR)
        assert state.context["new_name"] == "Xbox Series X"

    async def test_old_name_preserved_in_context(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _msg_update("Xbox Series X"))

        state = get_state(_USER_STR)
        assert state.context["old_name"] == _OLD_NAME

    async def test_shows_confirm_keyboard(self, tables, item, bot_session):
        bot, sess = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _msg_update("Xbox Series X"))

        send_calls = [m for m in sess.sent if isinstance(m, SendMessage)]
        confirm_calls = [m for m in send_calls if m.reply_markup is not None]
        assert len(confirm_calls) == 1
        all_buttons = [btn for row in confirm_calls[0].reply_markup.inline_keyboard for btn in row]
        cb_data = [btn.callback_data for btn in all_buttons]
        assert "CRN:yes" in cb_data
        assert "CRN:no" in cb_data


class TestRenameConfirm:
    async def _setup(self, bot):
        await dp.feed_update(bot, _cb_update(f"RN:{_ITEM_ID}"))
        await dp.feed_update(bot, _msg_update("Xbox Series X"))

    async def test_confirm_updates_item_name(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _cb_update("CRN:yes"))

        updated = get_item(_USER_STR, _ITEM_ID)
        assert updated is not None
        assert updated.name == "Xbox Series X"

    async def test_confirm_clears_fsm_state(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _cb_update("CRN:yes"))

        assert get_state(_USER_STR) is None

    async def test_cancel_preserves_old_name(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _cb_update("CRN:no"))

        unchanged = get_item(_USER_STR, _ITEM_ID)
        assert unchanged is not None
        assert unchanged.name == _OLD_NAME

    async def test_cancel_clears_fsm_state(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup(bot)
        await dp.feed_update(bot, _cb_update("CRN:no"))

        assert get_state(_USER_STR) is None
