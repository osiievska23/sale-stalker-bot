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
    Chat,
    Message,
    Update,
    User as TgUser,
)

from bot_handler.handler import dp
from shared.db import (
    create_item,
    create_monitoring,
    get_or_create_shop_by_domain,
    get_state,
)
from shared.models import AvailabilityStatus, ConversationStep, Item, Monitoring, Price
from shared.scraper_client import ScrapedProduct

_USER_ID = 789
_USER_STR = "789"
_TEST_URL = "https://testshop.example.com/product-123"

_SCRAPED = ScrapedProduct(
    shop_name="Testshop",
    product_name="PlayStation 5",
    price=Price(amount=Decimal("18999"), currency="UAH"),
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


def _make_item(user_id: str = _USER_STR, name: str = "PlayStation 5") -> Item:
    now = datetime.now(timezone.utc)
    return Item(
        item_id=str(uuid.uuid4()),
        telegram_user_id=user_id,
        name=name,
        created_at=now,
        updated_at=now,
    )


def _make_monitoring(item: Item, url: str) -> Monitoring:
    now = datetime.now(timezone.utc)
    shop_id = get_or_create_shop_by_domain("testshop.example.com", "Testshop")
    return Monitoring(
        shop_id=shop_id,
        item_id=item.item_id,
        telegram_user_id=item.telegram_user_id,
        shop_name="Testshop",
        product_url=url,
        availability_status=AvailabilityStatus.IN_STOCK,
        created_at=now,
        updated_at=now,
    )


class TestUrlAlreadyTracked:
    async def test_replies_already_monitoring(self, tables, bot_session):
        bot, sess = bot_session
        item = _make_item()
        create_item(item)
        create_monitoring(_make_monitoring(item, _TEST_URL))

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        send_calls = [m for m in sess.sent if isinstance(m, SendMessage)]
        assert any("already" in (m.text or "").lower() for m in send_calls)

    async def test_no_fsm_state_written(self, tables, bot_session):
        bot, _ = bot_session
        item = _make_item()
        create_item(item)
        create_monitoring(_make_monitoring(item, _TEST_URL))

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        assert get_state(_USER_STR) is None


class TestUrlNewNoExistingItems:
    async def test_transitions_to_confirming_create(self, tables, bot_session):
        bot, _ = bot_session
        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.CONFIRMING_CREATE


class TestUrlInIdleScraperUnavailable:
    async def test_creates_item_in_unknown_state_and_enqueues_retry(self, tables, bot_session):
        from shared.db import get_items_for_user, get_monitorings_for_item
        from shared.scraper_client import ScraperUnavailableError

        bot, _ = bot_session

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.conversations.create_monitoring.enqueue_retry", new_callable=AsyncMock) as mock_enqueue:
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        items = get_items_for_user(_USER_STR)
        assert len(items) == 1
        monitorings = get_monitorings_for_item(items[0].item_id)
        assert len(monitorings) == 1
        assert monitorings[0].availability_status == AvailabilityStatus.UNKNOWN
        mock_enqueue.assert_called_once()


class TestUrlNewNoExistingItemsData:
    async def test_context_contains_shop_data(self, tables, bot_session):
        bot, _ = bot_session
        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        shops = state.context.get("shops", [])
        assert len(shops) == 1
        assert shops[0]["url"] == _TEST_URL
        assert shops[0]["shop_name"] == "Testshop"
        assert shops[0]["price_amount"] == "18999"

    async def test_product_name_used_as_item_name(self, tables, bot_session):
        bot, _ = bot_session
        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        assert state.context["item_name"] == "PlayStation 5"


class TestUrlNewWithMatchingItem:
    async def test_transitions_to_awaiting_existing_item_action(self, tables, bot_session):
        bot, _ = bot_session
        item = _make_item(name="PlayStation 5")
        create_item(item)

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.AWAITING_EXISTING_ITEM_ACTION

    async def test_context_contains_scraped_data(self, tables, bot_session):
        bot, _ = bot_session
        item = _make_item(name="PlayStation 5")
        create_item(item)

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        scraped = state.context.get("scraped", {})
        assert scraped["url"] == _TEST_URL
        assert scraped["shop_name"] == "Testshop"

    async def test_keyboard_shown_with_merge_option(self, tables, bot_session):
        bot, sess = bot_session
        item = _make_item(name="PlayStation 5")
        create_item(item)

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        kb = edit_calls[0].reply_markup
        assert kb is not None
        all_buttons = [btn for row in kb.inline_keyboard for btn in row]
        merge_buttons = [b for b in all_buttons if b.callback_data and b.callback_data.startswith("CM:merge:")]
        new_buttons = [b for b in all_buttons if b.callback_data == "CM:new"]
        assert len(merge_buttons) >= 1
        assert len(new_buttons) == 1

    async def test_non_matching_item_name_goes_to_confirming_create(self, tables, bot_session):
        bot, _ = bot_session
        item = _make_item(name="iPhone 15")
        create_item(item)

        with patch("bot_handler.conversations.create_monitoring.is_safe_url", return_value=True), \
             patch("bot_handler.conversations.create_monitoring.scrape_url", new=AsyncMock(return_value=_SCRAPED)):
            await dp.feed_update(bot, _msg_update(_TEST_URL))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.CONFIRMING_CREATE
