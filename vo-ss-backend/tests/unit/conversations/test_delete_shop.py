from __future__ import annotations

import uuid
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
from shared.db import (
    create_item,
    create_monitoring,
    get_monitorings_for_item,
    get_or_create_shop_by_domain,
    get_state,
)
from shared.models import AvailabilityStatus, ConversationStep, Item, Monitoring, Price

_USER_ID = 222
_USER_STR = "222"
_ITEM_ID = "item-del-shop-test"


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
def item_with_two_shops(tables):
    now = datetime.now(timezone.utc)
    it = Item(
        item_id=_ITEM_ID,
        telegram_user_id=_USER_STR,
        name="PlayStation 5",
        created_at=now,
        updated_at=now,
    )
    create_item(it)

    shop_id_a = get_or_create_shop_by_domain("shopa.ua", "ShopA")
    shop_id_b = get_or_create_shop_by_domain("shopb.ua", "ShopB")

    create_monitoring(Monitoring(
        shop_id=shop_id_a,
        item_id=_ITEM_ID,
        telegram_user_id=_USER_STR,
        shop_name="ShopA",
        product_url="https://shopa.ua/ps5",
        current_price=Price(amount=Decimal("19999"), currency="UAH"),
        availability_status=AvailabilityStatus.IN_STOCK,
        created_at=now,
        updated_at=now,
    ))
    create_monitoring(Monitoring(
        shop_id=shop_id_b,
        item_id=_ITEM_ID,
        telegram_user_id=_USER_STR,
        shop_name="ShopB",
        product_url="https://shopb.ua/ps5",
        current_price=Price(amount=Decimal("20999"), currency="UAH"),
        availability_status=AvailabilityStatus.IN_STOCK,
        created_at=now,
        updated_at=now,
    ))
    return it, shop_id_a, shop_id_b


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


class TestDeleteShopButton:
    async def test_shows_shop_list_keyboard(self, tables, item_with_two_shops, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 1
        kb = edit_calls[0].reply_markup
        assert kb is not None
        all_buttons = [btn for row in kb.inline_keyboard for btn in row]
        dss_buttons = [b for b in all_buttons if b.callback_data and b.callback_data.startswith("DSS:")]
        assert len(dss_buttons) == 2

    async def test_shop_buttons_contain_shop_names(self, tables, item_with_two_shops, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        all_buttons = [btn for row in edit_calls[0].reply_markup.inline_keyboard for btn in row]
        labels = [btn.text for btn in all_buttons]
        assert "ShopA" in labels
        assert "ShopB" in labels

    async def test_sets_state_with_item_id(self, tables, item_with_two_shops, bot_session):
        bot, _ = bot_session
        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))

        state = get_state(_USER_STR)
        assert state is not None
        assert state.step == ConversationStep.CONFIRMING_DELETE_SHOP
        assert state.context["item_id"] == _ITEM_ID

    async def test_dss_callback_data_within_64_bytes(self, tables, item_with_two_shops, bot_session):
        bot, sess = bot_session
        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        all_buttons = [btn for row in edit_calls[0].reply_markup.inline_keyboard for btn in row]
        for btn in all_buttons:
            if btn.callback_data:
                assert len(btn.callback_data.encode("utf-8")) <= 64


class TestShopSelection:
    async def test_selection_shows_confirmation(self, tables, item_with_two_shops, bot_session):
        bot, sess = bot_session
        _, shop_id_a, _ = item_with_two_shops

        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))
        await dp.feed_update(bot, _cb_update(f"DSS:{shop_id_a}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        assert len(edit_calls) == 2
        last_text = edit_calls[-1].text
        assert "ShopA" in last_text

    async def test_selection_updates_context(self, tables, item_with_two_shops, bot_session):
        bot, _ = bot_session
        _, shop_id_a, _ = item_with_two_shops

        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))
        await dp.feed_update(bot, _cb_update(f"DSS:{shop_id_a}"))

        state = get_state(_USER_STR)
        assert state.context["shop_id"] == shop_id_a
        assert state.context["shop_name"] == "ShopA"
        assert state.context["item_id"] == _ITEM_ID

    async def test_selection_shows_yes_no_buttons(self, tables, item_with_two_shops, bot_session):
        bot, sess = bot_session
        _, shop_id_a, _ = item_with_two_shops

        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))
        await dp.feed_update(bot, _cb_update(f"DSS:{shop_id_a}"))

        edit_calls = [m for m in sess.sent if isinstance(m, EditMessageText)]
        kb = edit_calls[-1].reply_markup
        all_buttons = [btn for row in kb.inline_keyboard for btn in row]
        cb_data = [btn.callback_data for btn in all_buttons]
        assert "CDS:yes" in cb_data
        assert "CDS:no" in cb_data


class TestDeleteShopConfirm:
    async def _setup(self, bot, item_with_two_shops):
        _, shop_id_a, _ = item_with_two_shops
        await dp.feed_update(bot, _cb_update(f"DS:{_ITEM_ID}"))
        await dp.feed_update(bot, _cb_update(f"DSS:{shop_id_a}"))
        return shop_id_a

    async def test_confirm_deletes_correct_shop(self, tables, item_with_two_shops, bot_session):
        bot, _ = bot_session
        _, shop_id_a, shop_id_b = item_with_two_shops
        await self._setup(bot, item_with_two_shops)

        await dp.feed_update(bot, _cb_update("CDS:yes"))

        monitorings = get_monitorings_for_item(_ITEM_ID)
        remaining_shop_ids = {m.shop_id for m in monitorings}
        assert shop_id_a not in remaining_shop_ids
        assert shop_id_b in remaining_shop_ids

    async def test_confirm_clears_fsm_state(self, tables, item_with_two_shops, bot_session):
        bot, _ = bot_session
        await self._setup(bot, item_with_two_shops)

        await dp.feed_update(bot, _cb_update("CDS:yes"))

        assert get_state(_USER_STR) is None

    async def test_cancel_leaves_both_shops(self, tables, item_with_two_shops, bot_session):
        bot, _ = bot_session
        _, shop_id_a, shop_id_b = item_with_two_shops
        await self._setup(bot, item_with_two_shops)

        await dp.feed_update(bot, _cb_update("CDS:no"))

        monitorings = get_monitorings_for_item(_ITEM_ID)
        assert len(monitorings) == 2
        remaining_shop_ids = {m.shop_id for m in monitorings}
        assert shop_id_a in remaining_shop_ids
        assert shop_id_b in remaining_shop_ids

    async def test_cancel_clears_fsm_state(self, tables, item_with_two_shops, bot_session):
        bot, _ = bot_session
        await self._setup(bot, item_with_two_shops)

        await dp.feed_update(bot, _cb_update("CDS:no"))

        assert get_state(_USER_STR) is None
