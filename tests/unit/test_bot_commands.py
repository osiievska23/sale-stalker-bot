from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import boto3
import pytest
from moto import mock_aws

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage
from aiogram.types import Chat, Message, Update, User as TgUser

from bot_handler.handler import dp
from shared.db import get_state, put_state
from shared.models import ConversationState, ConversationStep


class _MockSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list = []

    async def close(self) -> None:
        pass

    async def make_request(self, bot, method, timeout=None):
        self.sent.append(method)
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
def dynamodb_tables():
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
        yield ddb


@pytest.fixture
def bot_session():
    sess = _MockSession()
    bot = Bot(token="1234567890:AABBCCDDEEFFaabbccddeeff-1234567890", session=sess)
    return bot, sess


def _make_update(
    text: str,
    user_id: int = 123,
    username: str = "testuser",
    first_name: str = "Test",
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
    return Update(update_id=1, message=message)


class TestStartCommand:
    async def test_replies_with_greeting(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _make_update("/start", first_name="Alice"))
        assert len(sess.sent) == 1
        assert isinstance(sess.sent[0], SendMessage)
        assert "Alice" in sess.sent[0].text

    async def test_greeting_contains_instructions(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _make_update("/start"))
        text = sess.sent[0].text
        assert "/cancel" in text

    async def test_resets_existing_conversation_state(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id="123",
            step=ConversationStep.AWAITING_ITEM_NAME,
        ))
        assert get_state("123") is not None

        await dp.feed_update(bot, _make_update("/start", user_id=123))

        assert get_state("123") is None

    async def test_works_when_no_state_exists(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        # No state pre-created — should not raise
        await dp.feed_update(bot, _make_update("/start", user_id=123))
        assert len(sess.sent) == 1


class TestCancelCommand:
    async def test_replies_with_cancellation_confirmation(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _make_update("/cancel"))
        assert len(sess.sent) == 1
        assert isinstance(sess.sent[0], SendMessage)
        assert "cancel" in sess.sent[0].text.lower()

    async def test_resets_state_from_awaiting_item_name(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id="123",
            step=ConversationStep.AWAITING_ITEM_NAME,
        ))
        await dp.feed_update(bot, _make_update("/cancel", user_id=123))
        assert get_state("123") is None

    async def test_resets_state_from_awaiting_shop_urls(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id="123",
            step=ConversationStep.AWAITING_SHOP_URLS,
        ))
        await dp.feed_update(bot, _make_update("/cancel", user_id=123))
        assert get_state("123") is None

    async def test_resets_state_from_confirming_create(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id="123",
            step=ConversationStep.CONFIRMING_CREATE,
        ))
        await dp.feed_update(bot, _make_update("/cancel", user_id=123))
        assert get_state("123") is None

    async def test_works_when_no_state_exists(self, dynamodb_tables, bot_session):
        bot, sess = bot_session
        # Idempotent — no exception when no state exists
        await dp.feed_update(bot, _make_update("/cancel", user_id=123))
        assert len(sess.sent) == 1
