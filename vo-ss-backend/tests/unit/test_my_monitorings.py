from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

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
from shared.db import create_item, create_monitoring, get_or_create_shop_by_domain
from shared.models import AvailabilityStatus, Item, Monitoring, Price

_USER_ID = 789
_USER_STR = "789"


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
        text="Previous message",
    )
    cb = CallbackQuery(
        id="cb_test",
        from_user=tg_user,
        message=msg,
        data=data,
        chat_instance="test_chat_instance",
    )
    return Update(update_id=2, callback_query=cb)


class TestMyMonitoringsEmpty:
    async def test_empty_list_replies_no_monitorings(self, tables, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _msg_update("/my_monitorings"))

        assert len(sess.sent) == 1
        assert isinstance(sess.sent[0], SendMessage)
        assert "no monitorings" in sess.sent[0].text.lower()

    async def test_empty_list_has_no_keyboard(self, tables, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _msg_update("/my_monitorings"))

        msg = sess.sent[0]
        assert msg.reply_markup is None


class TestMyMonitoringsWithItems:
    async def test_keyboard_buttons_contain_correct_callback_data(self, tables, bot_session):
        bot, sess = bot_session
        now = datetime.now(timezone.utc)
        item = Item(
            item_id="test-item-id-abcd",
            telegram_user_id=_USER_STR,
            name="PlayStation 5",
            created_at=now,
            updated_at=now,
        )
        create_item(item)

        await dp.feed_update(bot, _msg_update("/my_monitorings"))

        assert len(sess.sent) == 1
        msg = sess.sent[0]
        assert isinstance(msg, SendMessage)
        flat = [btn for row in msg.reply_markup.inline_keyboard for btn in row]
        cb_data = [btn.callback_data for btn in flat]
        assert "VIEW:test-item-id-abcd" in cb_data

    async def test_keyboard_button_label_is_item_name(self, tables, bot_session):
        bot, sess = bot_session
        now = datetime.now(timezone.utc)
        create_item(Item(
            item_id="item-xyz-001",
            telegram_user_id=_USER_STR,
            name="Nintendo Switch",
            created_at=now,
            updated_at=now,
        ))

        await dp.feed_update(bot, _msg_update("/my_monitorings"))

        flat = [btn for row in sess.sent[0].reply_markup.inline_keyboard for btn in row]
        labels = [btn.text for btn in flat]
        assert "Nintendo Switch" in labels

    async def test_callback_data_within_64_bytes(self, tables, bot_session):
        bot, sess = bot_session
        now = datetime.now(timezone.utc)
        item_id = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
        create_item(Item(
            item_id=item_id,
            telegram_user_id=_USER_STR,
            name="Test Product",
            created_at=now,
            updated_at=now,
        ))

        await dp.feed_update(bot, _msg_update("/my_monitorings"))

        flat = [btn for row in sess.sent[0].reply_markup.inline_keyboard for btn in row]
        for btn in flat:
            assert len(btn.callback_data.encode("utf-8")) <= 64


class TestViewItemCallback:
    async def test_view_shows_item_name(self, tables, bot_session):
        bot, sess = bot_session
        now = datetime.now(timezone.utc)
        item_id = "item-aabb-1234"
        create_item(Item(
            item_id=item_id,
            telegram_user_id=_USER_STR,
            name="Nintendo Switch",
            created_at=now,
            updated_at=now,
        ))
        shop_id = get_or_create_shop_by_domain("testshop.ua", "TestShop")
        create_monitoring(Monitoring(
            shop_id=shop_id,
            item_id=item_id,
            telegram_user_id=_USER_STR,
            shop_name="TestShop",
            product_url="https://testshop.ua/switch",
            current_price=Price(amount=Decimal("14999"), currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
            created_at=now,
            updated_at=now,
        ))

        await dp.feed_update(bot, _cb_update(f"VIEW:{item_id}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        assert "Nintendo Switch" in edit_calls[0].text

    async def test_view_shows_shop_name_and_price(self, tables, bot_session):
        bot, sess = bot_session
        now = datetime.now(timezone.utc)
        item_id = "item-ccdd-5678"
        create_item(Item(
            item_id=item_id,
            telegram_user_id=_USER_STR,
            name="iPhone 15",
            created_at=now,
            updated_at=now,
        ))
        shop_id = get_or_create_shop_by_domain("citrus.ua", "Citrus")
        create_monitoring(Monitoring(
            shop_id=shop_id,
            item_id=item_id,
            telegram_user_id=_USER_STR,
            shop_name="Citrus",
            product_url="https://citrus.ua/iphone15",
            current_price=Price(amount=Decimal("42999"), currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
            created_at=now,
            updated_at=now,
        ))

        await dp.feed_update(bot, _cb_update(f"VIEW:{item_id}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        text = edit_calls[0].text
        assert "Citrus" in text
        assert "42999" in text

    async def test_view_action_buttons_callback_data_within_64_bytes(self, tables, bot_session):
        bot, sess = bot_session
        now = datetime.now(timezone.utc)
        item_id = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
        create_item(Item(
            item_id=item_id,
            telegram_user_id=_USER_STR,
            name="Test Product",
            created_at=now,
            updated_at=now,
        ))
        shop_id = get_or_create_shop_by_domain("shop.ua", "Shop")
        create_monitoring(Monitoring(
            shop_id=shop_id,
            item_id=item_id,
            telegram_user_id=_USER_STR,
            shop_name="Shop",
            product_url="https://shop.ua/product",
            current_price=None,
            availability_status=AvailabilityStatus.UNKNOWN,
            created_at=now,
            updated_at=now,
        ))

        await dp.feed_update(bot, _cb_update(f"VIEW:{item_id}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        markup = edit_calls[0].reply_markup
        all_buttons = [btn for row in markup.inline_keyboard for btn in row]
        for btn in all_buttons:
            assert len(btn.callback_data.encode("utf-8")) <= 64
