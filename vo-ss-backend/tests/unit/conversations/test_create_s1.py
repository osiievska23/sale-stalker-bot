from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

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
from shared.db import get_items_for_user, get_monitorings_for_item, get_state, put_state
from shared.models import AvailabilityStatus, ConversationState, ConversationStep, Price
from shared.scraper_client import ScraperUnavailableError, ScrapedProduct

_USER_ID = 123
_USER_STR = "123"

_SCRAPED = ScrapedProduct(
    shop_name="Testshop",
    product_name="PlayStation 5",
    price=Price(amount=Decimal("18999"), currency="UAH"),
    availability=AvailabilityStatus.IN_STOCK,
)

_CONFIRMING_CONTEXT = {
    "item_name": "PlayStation 5",
    "shops": [{
        "url": "https://testshop.example.com/ps5",
        "shop_name": "Testshop",
        "product_name": "PlayStation 5",
        "price_amount": "18999",
        "price_currency": "UAH",
        "availability": "IN_STOCK",
    }],
}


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
            AttributeDefinitions=[
                {"AttributeName": "domain", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "domain", "KeyType": "HASH"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield ddb


@pytest.fixture
def bot_session():
    sess = _MockSession()
    bot = Bot(token="1234567890:AABBCCDDEEFFaabbccddeeff-1234567890", session=sess)
    return bot, sess


def _msg_update(text: str, user_id: int = _USER_ID) -> Update:
    tg_user = TgUser(id=user_id, is_bot=False, first_name="Test")
    chat = Chat(id=user_id, type="private")
    message = Message(
        message_id=1,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text=text,
    )
    return Update(update_id=1, message=message)


def _cb_update(data: str, user_id: int = _USER_ID, message_id: int = 100) -> Update:
    tg_user = TgUser(id=user_id, is_bot=False, first_name="Test")
    chat = Chat(id=user_id, type="private")
    msg = Message(
        message_id=message_id,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text="Preview message",
    )
    cb = CallbackQuery(
        id="cb_test",
        from_user=tg_user,
        message=msg,
        data=data,
        chat_instance="test_chat_instance",
    )
    return Update(update_id=2, callback_query=cb)


class TestPlainTextInIdle:
    async def test_transitions_to_awaiting_shop_urls(self, tables, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _msg_update("PlayStation 5"))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.AWAITING_SHOP_URLS

    async def test_saves_item_name_in_context(self, tables, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _msg_update("PlayStation 5"))

        state = get_state(_USER_STR)
        assert state.context["item_name"] == "PlayStation 5"

    async def test_replies_with_url_prompt(self, tables, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _msg_update("PlayStation 5"))

        assert len(sess.sent) == 1
        assert isinstance(sess.sent[0], SendMessage)
        assert "URL" in sess.sent[0].text or "url" in sess.sent[0].text.lower()

    async def test_url_in_idle_is_not_handled(self, tables, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _msg_update("https://testshop.example.com/ps5"))

        # URL-first flow is T26; state should remain IDLE (no state written)
        state = get_state(_USER_STR)
        assert state is None


class TestUrlInAwaitingShopUrls:
    async def test_transitions_to_confirming_create(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
        ))

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update("https://testshop.example.com/ps5"))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.CONFIRMING_CREATE

    async def test_context_contains_shops_data(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
        ))

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update("https://testshop.example.com/ps5"))

        state = get_state(_USER_STR)
        shops = state.context["shops"]
        assert len(shops) == 1
        assert shops[0]["url"] == "https://testshop.example.com/ps5"
        assert shops[0]["shop_name"] == "Testshop"
        assert shops[0]["price_amount"] == "18999"

    async def test_scrape_called_for_each_url(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
        ))

        mock_scrape_url = AsyncMock(return_value=_SCRAPED)

        text = "https://shop1.example.com/ps5\nhttps://shop2.example.com/ps5"
        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=mock_scrape_url):
            await dp.feed_update(bot, _msg_update(text))

        assert mock_scrape_url.call_count == 2

    async def test_no_urls_sends_error_message(self, tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
        ))

        await dp.feed_update(bot, _msg_update("just some plain text"))

        assert len(sess.sent) == 1
        assert isinstance(sess.sent[0], SendMessage)
        state = get_state(_USER_STR)
        # State stays at AWAITING_SHOP_URLS
        assert state.step == ConversationStep.AWAITING_SHOP_URLS


class TestShopUrlsScraperUnavailable:
    async def test_creates_item_and_shop_in_unknown_state(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
        ))

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.conversations.create_monitoring.enqueue_retry", new_callable=AsyncMock) as mock_enqueue:
            await dp.feed_update(bot, _msg_update("https://testshop.example.com/ps5"))

        items = get_items_for_user(_USER_STR)
        assert len(items) == 1
        assert items[0].name == "PlayStation 5"

        monitorings = get_monitorings_for_item(items[0].item_id)
        assert len(monitorings) == 1
        assert monitorings[0].availability_status == AvailabilityStatus.UNKNOWN
        assert monitorings[0].current_price is None
        mock_enqueue.assert_called_once()

    async def test_clears_fsm_state_immediately(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
        ))

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.conversations.create_monitoring.enqueue_retry", new_callable=AsyncMock):
            await dp.feed_update(bot, _msg_update("https://testshop.example.com/ps5"))

        assert get_state(_USER_STR) is None


class TestConfirmCreate:
    async def test_creates_item_in_dynamodb(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:yes"))

        items = get_items_for_user(_USER_STR)
        assert len(items) == 1
        assert items[0].name == "PlayStation 5"
        assert items[0].telegram_user_id == _USER_STR

    async def test_creates_shop_in_dynamodb(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:yes"))

        items = get_items_for_user(_USER_STR)
        monitorings = get_monitorings_for_item(items[0].item_id)
        assert len(monitorings) == 1
        assert monitorings[0].telegram_user_id == _USER_STR
        assert monitorings[0].product_url == "https://testshop.example.com/ps5"
        assert monitorings[0].shop_name == "Testshop"
        assert monitorings[0].current_price is not None
        assert monitorings[0].current_price.amount == Decimal("18999")

    async def test_deletes_fsm_state_after_confirm(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:yes"))

        assert get_state(_USER_STR) is None

    async def test_replies_with_success_message(self, tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:yes"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        assert "PlayStation 5" in edit_calls[0].text


class TestCancelCreate:
    async def test_no_item_written_on_cancel(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:no"))

        items = get_items_for_user(_USER_STR)
        assert len(items) == 0

    async def test_deletes_fsm_state_after_cancel(self, tables, bot_session):
        bot, _ = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:no"))

        assert get_state(_USER_STR) is None

    async def test_replies_with_cancellation_message(self, tables, bot_session):
        bot, sess = bot_session
        put_state(ConversationState(
            telegram_user_id=_USER_STR,
            step=ConversationStep.CONFIRMING_CREATE,
            context=_CONFIRMING_CONTEXT,
        ))

        await dp.feed_update(bot, _cb_update("CM:no"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        assert "cancel" in edit_calls[0].text.lower()
