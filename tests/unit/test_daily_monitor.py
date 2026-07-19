from __future__ import annotations

from decimal import Decimal
from unittest.mock import ANY, AsyncMock, patch

import boto3
import pytest
from moto import mock_aws

from daily_monitor.handler import run_monitor
from daily_monitor.scrapers.base import ScrapedProduct
from shared.db import create_item, create_monitoring, get_monitorings_for_item
from shared.models import AvailabilityStatus, Item, Monitoring, Price


@pytest.fixture(autouse=True)
def aws_credentials(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "test")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "test")
    monkeypatch.delenv("DYNAMODB_ENDPOINT", raising=False)
    monkeypatch.delenv("DYNAMODB_TABLE_PREFIX", raising=False)


@pytest.fixture()
def tables():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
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
        yield ddb


def _item(item_id="i1", user_id="u1", name="PlayStation 5") -> Item:
    return Item(item_id=item_id, telegram_user_id=user_id, name=name)


def _monitoring(
    shop_id="s1",
    item_id="i1",
    user_id="u1",
    price_amount: str | None = None,
    availability: AvailabilityStatus = AvailabilityStatus.IN_STOCK,
) -> Monitoring:
    price = Price(amount=Decimal(price_amount), currency="UAH") if price_amount is not None else None
    return Monitoring(
        shop_id=shop_id,
        item_id=item_id,
        telegram_user_id=user_id,
        shop_name="TestShop",
        product_url=f"https://testshop.ua/{item_id}/{shop_id}",
        current_price=price,
        availability_status=availability,
    )


def _scraped(
    price_amount: str | None = None,
    availability: AvailabilityStatus = AvailabilityStatus.IN_STOCK,
) -> ScrapedProduct:
    price = Price(amount=Decimal(price_amount), currency="UAH") if price_amount is not None else None
    return ScrapedProduct(
        shop_name="TestShop",
        product_name="Test Product",
        price=price,
        availability=availability,
    )


class TestPriceChanged:
    async def test_update_monitoring_stores_new_price(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("800"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                await run_monitor("i1")

        updated = get_monitorings_for_item("i1")[0]
        assert updated.current_price is not None
        assert updated.current_price.amount == Decimal("800")

    async def test_notification_sent_with_correct_user_id(self, tables):
        create_item(_item(user_id="u42"))
        create_monitoring(_monitoring(price_amount="1000", user_id="u42"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("800"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                await run_monitor("i1")

        mock_notify.assert_called_once_with("u42", ANY)

    async def test_price_drop_notification_contains_drop_emoji(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("800"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                await run_monitor("i1")

        text = mock_notify.call_args[0][1]
        assert "📉" in text

    async def test_price_up_notification_contains_up_emoji(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="800"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("1000"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                await run_monitor("i1")

        text = mock_notify.call_args[0][1]
        assert "📈" in text

    async def test_counters_on_price_change(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("800"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                stats = await run_monitor("i1")

        assert stats.shops_checked == 1
        assert stats.price_changes_detected == 1
        assert stats.scrape_errors == 0


class TestNoChange:
    async def test_monitoring_not_updated_when_price_unchanged(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("1000"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                await run_monitor("i1")

        mock_notify.assert_not_called()

    async def test_no_notification_when_price_unchanged(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="500"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("500"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                await run_monitor("i1")

        mock_notify.assert_not_called()

    async def test_counters_on_no_change(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="999"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("999"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                stats = await run_monitor("i1")

        assert stats.shops_checked == 1
        assert stats.price_changes_detected == 0
        assert stats.scrape_errors == 0


class TestScrapeFailure:
    async def test_failed_scrape_sets_availability_unknown(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(side_effect=Exception("connection timeout"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                await run_monitor("i1")

        updated = get_monitorings_for_item("i1")[0]
        assert updated.availability_status == AvailabilityStatus.UNKNOWN

    async def test_failed_scrape_does_not_send_notification(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(side_effect=Exception("timeout"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                await run_monitor("i1")

        mock_notify.assert_not_called()

    async def test_failed_scrape_does_not_abort_other_shops(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(shop_id="s1", price_amount="1000"))
        create_monitoring(_monitoring(shop_id="s2", price_amount="1000"))

        call_count = 0

        async def scrape_side_effect(url):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("first shop failed")
            return _scraped("800")

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(side_effect=scrape_side_effect)
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock) as mock_notify:
                stats = await run_monitor("i1")

        assert stats.scrape_errors == 1
        assert stats.shops_checked == 1
        assert stats.price_changes_detected == 1
        mock_notify.assert_called_once()

    async def test_counters_on_scrape_failure(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(side_effect=Exception("error"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                stats = await run_monitor("i1")

        assert stats.scrape_errors == 1
        assert stats.shops_checked == 0
        assert stats.price_changes_detected == 0

    async def test_failure_is_logged(self, tables, caplog):
        import logging
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(side_effect=Exception("boom"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                with caplog.at_level(logging.WARNING, logger="daily_monitor.handler"):
                    await run_monitor("i1")

        assert any("Scrape failed" in r.message for r in caplog.records)


class TestItemIdFilter:
    async def test_item_id_filter_only_scrapes_target_item(self, tables):
        create_item(_item(item_id="i1"))
        create_item(_item(item_id="i2", name="Nintendo Switch"))
        create_monitoring(_monitoring(shop_id="s1", item_id="i1", price_amount="1000"))
        create_monitoring(_monitoring(shop_id="s2", item_id="i2", price_amount="2000"))

        scraped_urls: list[str] = []

        async def capture_scrape(url):
            scraped_urls.append(url)
            return _scraped("999")

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(side_effect=capture_scrape)
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                await run_monitor("i1")

        assert len(scraped_urls) == 1
        assert "i1" in scraped_urls[0]

    async def test_item_id_filter_skips_other_items(self, tables):
        create_item(_item(item_id="i1"))
        create_item(_item(item_id="i2", name="Nintendo Switch"))
        create_monitoring(_monitoring(shop_id="s1", item_id="i1", price_amount="1000"))
        create_monitoring(_monitoring(shop_id="s2", item_id="i2", price_amount="2000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("800"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                stats = await run_monitor("i1")

        assert stats.shops_checked == 1

    async def test_no_item_id_processes_all_items(self, tables):
        create_item(_item(item_id="i1"))
        create_item(_item(item_id="i2", name="Nintendo Switch"))
        create_monitoring(_monitoring(shop_id="s1", item_id="i1", price_amount="1000"))
        create_monitoring(_monitoring(shop_id="s2", item_id="i2", price_amount="2000"))

        with patch("daily_monitor.handler.GenericScraper") as MockScraper:
            MockScraper.return_value.scrape = AsyncMock(return_value=_scraped("999"))
            with patch("daily_monitor.handler.send_notification", new_callable=AsyncMock):
                stats = await run_monitor()

        assert stats.shops_checked == 2

    async def test_empty_item_returns_zero_counters(self, tables):
        stats = await run_monitor("nonexistent-id")

        assert stats.shops_checked == 0
        assert stats.price_changes_detected == 0
        assert stats.scrape_errors == 0
