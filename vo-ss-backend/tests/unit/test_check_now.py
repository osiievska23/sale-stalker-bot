from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import boto3
import pytest
from moto import mock_aws

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from aiogram.types import User as TgUser

from bot_handler.handler import dp
from shared.db import create_item, get_item, update_item
from shared.models import Item

_USER_ID = 555
_USER_STR = "555"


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
            TableName="price_history",
            AttributeDefinitions=[
                {"AttributeName": "item_id", "AttributeType": "S"},
                {"AttributeName": "checked_at_shop_id", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "item_id", "KeyType": "HASH"},
                {"AttributeName": "checked_at_shop_id", "KeyType": "RANGE"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield ddb


@pytest.fixture
def bot_session():
    sess = _MockSession()
    bot = Bot(token="1234567890:AABBCCDDEEFFaabbccddeeff-1234567890", session=sess)
    return bot, sess


def _cb_update(data: str, user_id: int = _USER_ID) -> Update:
    tg_user = TgUser(id=user_id, is_bot=False, first_name="Test")
    chat = Chat(id=user_id, type="private")
    msg = Message(
        message_id=10,
        from_user=tg_user,
        chat=chat,
        date=datetime.now(timezone.utc),
        text="Previous",
    )
    cb = CallbackQuery(id="cb1", from_user=tg_user, message=msg, data=data, chat_instance="ci")
    return Update(update_id=1, callback_query=cb)


def _seed_item(item_id: str = "i1", name: str = "PlayStation 5", last_check_at: datetime | None = None) -> Item:
    item = Item(item_id=item_id, telegram_user_id=_USER_STR, name=name)
    create_item(item)
    if last_check_at is not None:
        update_item(item.model_copy(update={"last_manual_check_at": last_check_at}))
    return item


def _acq(sess: _MockSession) -> list[AnswerCallbackQuery]:
    return [m for m in sess.sent if isinstance(m, AnswerCallbackQuery)]


def _sends(sess: _MockSession) -> list[SendMessage]:
    return [m for m in sess.sent if isinstance(m, SendMessage)]


class TestCooldownActive:
    async def test_shows_please_wait_alert(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item(last_check_at=datetime.now(timezone.utc) - timedelta(minutes=2))

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        alerts = [m for m in _acq(sess) if m.show_alert]
        assert len(alerts) == 1
        assert "Please wait" in alerts[0].text

    async def test_cooldown_message_mentions_minutes(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item(last_check_at=datetime.now(timezone.utc) - timedelta(minutes=8))

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        alert = [m for m in _acq(sess) if m.show_alert][0]
        assert "minute" in alert.text

    async def test_last_manual_check_at_not_updated(self, tables, bot_session):
        bot, sess = bot_session
        original = datetime.now(timezone.utc) - timedelta(minutes=3)
        _seed_item(last_check_at=original)

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        stored = get_item(_USER_STR, "i1")
        assert stored.last_manual_check_at is not None
        last = stored.last_manual_check_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        # Should still be ~3 min ago, not freshly reset to now
        assert (datetime.now(timezone.utc) - last).total_seconds() > 60

    async def test_monitor_not_invoked(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item(last_check_at=datetime.now(timezone.utc) - timedelta(minutes=1))

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock) as mock_run:
            await dp.feed_update(bot, _cb_update("CN:i1"))
            await asyncio.sleep(0)

        mock_run.assert_not_called()

    async def test_no_checking_message_sent(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item(last_check_at=datetime.now(timezone.utc) - timedelta(minutes=5))

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        assert len(_sends(sess)) == 0


class TestCooldownElapsed:
    async def test_sends_checking_reply(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item()  # last_check_at=None → never checked

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        sends = _sends(sess)
        assert len(sends) == 1
        assert "⏳" in sends[0].text

    async def test_checking_reply_contains_item_name(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item(item_id="i9", name="Nintendo Switch")

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i9"))

        assert "Nintendo Switch" in _sends(sess)[0].text

    async def test_last_manual_check_at_updated(self, tables, bot_session):
        bot, sess = bot_session
        old = datetime.now(timezone.utc) - timedelta(hours=2)
        _seed_item(last_check_at=old)

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        stored = get_item(_USER_STR, "i1")
        assert stored.last_manual_check_at is not None
        last = stored.last_manual_check_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        assert (datetime.now(timezone.utc) - last).total_seconds() < 10

    async def test_last_manual_check_at_set_when_previously_none(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item()  # last_check_at=None

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock):
            await dp.feed_update(bot, _cb_update("CN:i1"))

        stored = get_item(_USER_STR, "i1")
        assert stored.last_manual_check_at is not None

    async def test_monitor_invoked_with_item_id(self, tables, bot_session):
        bot, sess = bot_session
        _seed_item(item_id="i7")

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock) as mock_run:
            await dp.feed_update(bot, _cb_update("CN:i7"))
            await asyncio.sleep(0)

        mock_run.assert_called_once_with("i7", "PlayStation 5")

    async def test_expired_cooldown_also_invokes_monitor(self, tables, bot_session):
        bot, sess = bot_session
        expired = datetime.now(timezone.utc) - timedelta(hours=1)
        _seed_item(last_check_at=expired)

        with patch("bot_handler.commands.check_now._trigger_check", new_callable=AsyncMock) as mock_run:
            await dp.feed_update(bot, _cb_update("CN:i1"))
            await asyncio.sleep(0)

        mock_run.assert_called_once_with("i1", "PlayStation 5")


class TestTriggerCheckScrapeOutcomes:
    async def test_successful_scrape_applies_result(self, tables):
        from decimal import Decimal

        from bot_handler.commands.check_now import _trigger_check
        from shared.db import create_monitoring, get_monitorings_for_item
        from shared.models import AvailabilityStatus, Monitoring, Price
        from shared.scraper_client import ScrapedProduct

        _seed_item(item_id="i1")
        create_monitoring(Monitoring(
            shop_id="s1", item_id="i1", telegram_user_id=_USER_STR,
            shop_name="TestShop", product_url="https://testshop.ua/p",
            current_price=Price(amount=Decimal("1000"), currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
        ))

        scraped = ScrapedProduct(
            shop_name="TestShop", product_name="Test",
            price=Price(amount=Decimal("800"), currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )
        with patch("bot_handler.commands.check_now.scrape_url", new=AsyncMock(return_value=scraped)), \
             patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
            await _trigger_check("i1", "PlayStation 5")

        updated = get_monitorings_for_item("i1")[0]
        assert updated.current_price.amount == Decimal("800")

    async def test_content_failure_marks_unknown(self, tables):
        from decimal import Decimal

        from bot_handler.commands.check_now import _trigger_check
        from shared.db import create_monitoring, get_monitorings_for_item
        from shared.models import AvailabilityStatus, Monitoring, Price
        from shared.scraper_client import ScrapeFailedError

        _seed_item(item_id="i1")
        create_monitoring(Monitoring(
            shop_id="s1", item_id="i1", telegram_user_id=_USER_STR,
            shop_name="TestShop", product_url="https://testshop.ua/p",
            current_price=Price(amount=Decimal("1000"), currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
        ))

        with patch("bot_handler.commands.check_now.scrape_url", new=AsyncMock(side_effect=ScrapeFailedError("no price"))):
            await _trigger_check("i1", "PlayStation 5")

        updated = get_monitorings_for_item("i1")[0]
        assert updated.availability_status == AvailabilityStatus.UNKNOWN

    async def test_no_price_change_sends_no_change_notification(self, tables):
        from decimal import Decimal

        from bot_handler.commands.check_now import _trigger_check
        from shared.db import create_monitoring
        from shared.models import AvailabilityStatus, Monitoring, Price
        from shared.scraper_client import ScrapedProduct

        _seed_item(item_id="i1")
        create_monitoring(Monitoring(
            shop_id="s1", item_id="i1", telegram_user_id=_USER_STR,
            shop_name="TestShop", product_url="https://testshop.ua/p",
            current_price=Price(amount=Decimal("1000"), currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
        ))

        scraped = ScrapedProduct(
            shop_name="TestShop", product_name="Test",
            price=Price(amount=Decimal("1000"), currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )
        with patch("bot_handler.commands.check_now.scrape_url", new=AsyncMock(return_value=scraped)), \
             patch("bot_handler.commands.check_now.send_notification", new_callable=AsyncMock) as mock_notify:
            await _trigger_check("i1", "PlayStation 5")

        mock_notify.assert_called_once()
        assert mock_notify.call_args.args[0] == _USER_STR
        assert "no changes" in mock_notify.call_args.args[1].lower()

    async def test_scraper_unavailable_enqueues_retry(self, tables):
        from decimal import Decimal

        from bot_handler.commands.check_now import _trigger_check
        from shared.db import create_monitoring
        from shared.models import AvailabilityStatus, Monitoring, Price
        from shared.scraper_client import ScraperUnavailableError

        _seed_item(item_id="i1")
        create_monitoring(Monitoring(
            shop_id="s1", item_id="i1", telegram_user_id=_USER_STR,
            shop_name="TestShop", product_url="https://testshop.ua/p",
            current_price=Price(amount=Decimal("1000"), currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
        ))

        with patch("bot_handler.commands.check_now.scrape_url", new=AsyncMock(side_effect=ScraperUnavailableError("down"))), \
             patch("bot_handler.commands.check_now.enqueue_retry", new_callable=AsyncMock) as mock_enqueue:
            await _trigger_check("i1", "PlayStation 5")

        mock_enqueue.assert_called_once()
