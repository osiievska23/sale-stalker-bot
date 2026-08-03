from __future__ import annotations

import uuid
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
from shared.db import (
    create_item,
    create_monitoring,
    get_monitorings_for_item,
    get_or_create_shop_by_domain,
    get_state,
)
from shared.models import AvailabilityStatus, ConversationStep, Item, Monitoring, Price
from shared.scraper_client import ScraperUnavailableError, ScrapedProduct

_USER_ID = 111
_USER_STR = "111"
_ITEM_ID = "item-add-shop-test"
_TEST_URL = "https://newshop.example.com/product-456"

_SCRAPED = ScrapedProduct(
    shop_name="NewShop",
    product_name="PlayStation 5",
    price=Price(amount=Decimal("19999"), currency="UAH"),
    availability=AvailabilityStatus.IN_STOCK,
)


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
        name="PlayStation 5",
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
        message_id=1,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text=text,
    )
    return Update(update_id=2, message=message)


class TestAddShopButton:
    async def test_sets_state_to_awaiting_new_shop_url(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.AWAITING_NEW_SHOP_URL

    async def test_saves_item_id_in_context(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        state = get_state(_USER_STR)
        assert state.context["item_id"] == _ITEM_ID

    async def test_sends_url_prompt(self, tables, item, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        send_calls = [m for m in sess.sent if isinstance(m, SendMessage)]
        assert len(send_calls) == 1
        assert "url" in send_calls[0].text.lower()


class TestAddShopUrl:
    async def test_transitions_to_confirming_add_shop(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.CONFIRMING_ADD_SHOP

    async def test_context_contains_shop_data(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        shop = state.context.get("shop", {})
        assert shop["url"] == _TEST_URL
        assert shop["shop_name"] == "NewShop"
        assert shop["price_amount"] == "19999"

    async def test_item_id_preserved_in_context(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        assert state.context["item_id"] == _ITEM_ID

    async def test_unsafe_url_replies_error(self, tables, item, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=False):
            await dp.feed_update(bot, _msg_update("https://192.168.1.1/product"))

        send_calls = [m for m in sess.sent if isinstance(m, SendMessage)]
        assert any("valid" in (m.text or "").lower() for m in send_calls)

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.AWAITING_NEW_SHOP_URL


class TestAddShopConfirm:
    async def _setup_confirming_state(self, bot, bot_session):
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))
        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

    async def test_confirm_creates_monitoring_record(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup_confirming_state(bot, bot_session)

        await dp.feed_update(bot, _cb_update("CAS:yes"))

        monitorings = get_monitorings_for_item(_ITEM_ID)
        assert len(monitorings) == 1
        assert monitorings[0].product_url == _TEST_URL
        assert monitorings[0].shop_name == "NewShop"

    async def test_confirm_clears_fsm_state(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup_confirming_state(bot, bot_session)

        await dp.feed_update(bot, _cb_update("CAS:yes"))

        assert get_state(_USER_STR) is None

    async def test_confirm_stores_correct_price(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup_confirming_state(bot, bot_session)

        await dp.feed_update(bot, _cb_update("CAS:yes"))

        monitorings = get_monitorings_for_item(_ITEM_ID)
        assert monitorings[0].current_price is not None
        assert monitorings[0].current_price.amount == Decimal("19999")
        assert monitorings[0].current_price.currency == "UAH"

    async def test_cancel_writes_no_record(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup_confirming_state(bot, bot_session)

        await dp.feed_update(bot, _cb_update("CAS:no"))

        monitorings = get_monitorings_for_item(_ITEM_ID)
        assert len(monitorings) == 0

    async def test_cancel_clears_fsm_state(self, tables, item, bot_session):
        bot, _ = bot_session
        await self._setup_confirming_state(bot, bot_session)

        await dp.feed_update(bot, _cb_update("CAS:no"))

        assert get_state(_USER_STR) is None


class TestAddShopScraperUnavailable:
    async def test_creates_monitoring_in_unknown_state_and_enqueues_retry(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.conversations.add_shop.enqueue_retry", new_callable=AsyncMock) as mock_enqueue:
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        monitorings = get_monitorings_for_item(_ITEM_ID)
        assert len(monitorings) == 1
        assert monitorings[0].product_url == _TEST_URL
        assert monitorings[0].availability_status == AvailabilityStatus.UNKNOWN
        assert monitorings[0].current_price is None
        mock_enqueue.assert_called_once()

    async def test_clears_fsm_state_immediately(self, tables, item, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.conversations.add_shop.enqueue_retry", new_callable=AsyncMock):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        assert get_state(_USER_STR) is None

    async def test_sends_pending_message_to_user(self, tables, item, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"AS:{_ITEM_ID}"))

        with patch("bot_handler.conversations.add_shop.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.add_shop.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.conversations.add_shop.enqueue_retry", new_callable=AsyncMock):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert any("couldn't verify" in (m.text or "").lower() for m in edit_calls)
