from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, patch

import boto3
import pytest
from moto import mock_aws

from shared.db import create_item, create_monitoring, get_monitorings_for_item
from shared.models import AvailabilityStatus, Item, Monitoring, Price
from shared.scraper_client import ScraperUnavailableError
from sweep.handler import run_sweep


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


def _item(item_id="i1", user_id="u1", name="PlayStation 5") -> Item:
    return Item(item_id=item_id, telegram_user_id=user_id, name=name)


def _monitoring(
    shop_id="s1", item_id="i1", user_id="u1",
    price_amount: str | None = None,
    availability: AvailabilityStatus = AvailabilityStatus.IN_STOCK,
) -> Monitoring:
    price = Price(amount=Decimal(price_amount), currency="UAH") if price_amount is not None else None
    return Monitoring(
        shop_id=shop_id, item_id=item_id, telegram_user_id=user_id,
        shop_name="TestShop", product_url=f"https://testshop.ua/{item_id}/{shop_id}",
        current_price=price, availability_status=availability,
    )


def _result(price_amount: str | None = None, availability: str = "IN_STOCK") -> dict:
    price = {"amount": price_amount, "currency": "UAH"} if price_amount is not None else None
    return {
        "status": "OK",
        "shop_name": "TestShop",
        "product_name": "Test Product",
        "price": price,
        "availability": availability,
    }


class TestPriceChanged:
    async def test_update_monitoring_stores_new_price(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[_result("800")])):
            with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
                with patch("sweep.handler.send_notification", new_callable=AsyncMock):
                    await run_sweep()

        updated = get_monitorings_for_item("i1")[0]
        assert updated.current_price.amount == Decimal("800")

    async def test_counters_on_price_change(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[_result("800")])):
            with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
                with patch("sweep.handler.send_notification", new_callable=AsyncMock):
                    stats = await run_sweep()

        assert stats.shops_checked == 1
        assert stats.price_changes_detected == 1
        assert stats.scrape_errors == 0
        assert stats.retries_enqueued == 0


class TestNoChange:
    async def test_no_notification_when_price_unchanged(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="500"))

        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[_result("500")])):
            with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock) as mock_notify:
                with patch("sweep.handler.send_notification", new_callable=AsyncMock):
                    stats = await run_sweep()

        mock_notify.assert_not_called()
        assert stats.price_changes_detected == 0


class TestContentFailure:
    async def test_error_status_sets_availability_unknown(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        error_result = {"status": "ERROR", "error_message": "No price found"}
        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[error_result])):
            with patch("sweep.handler.send_notification", new_callable=AsyncMock):
                stats = await run_sweep()

        updated = get_monitorings_for_item("i1")[0]
        assert updated.availability_status == AvailabilityStatus.UNKNOWN
        assert stats.scrape_errors == 1
        assert stats.retries_enqueued == 0


class TestScraperUnavailable:
    async def test_transport_failure_enqueues_retry_for_every_shop_in_chunk(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(shop_id="s1", price_amount="1000"))
        create_monitoring(_monitoring(shop_id="s2", price_amount="1000"))

        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(side_effect=ScraperUnavailableError("down"))):
            with patch("sweep.handler.enqueue_retry", new_callable=AsyncMock) as mock_enqueue:
                with patch("sweep.handler.send_notification", new_callable=AsyncMock):
                    stats = await run_sweep()

        assert mock_enqueue.call_count == 2
        assert stats.retries_enqueued == 2
        assert stats.shops_checked == 0


class TestEmpty:
    async def test_no_monitorings_returns_zero_counters(self, tables):
        stats = await run_sweep()

        assert stats.shops_checked == 0
        assert stats.price_changes_detected == 0
        assert stats.scrape_errors == 0
        assert stats.retries_enqueued == 0


class TestSweepSummaryNotification:
    async def test_no_change_sends_summary_with_no_price_changes(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="500"))

        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[_result("500")])):
            with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
                with patch("sweep.handler.send_notification", new_callable=AsyncMock) as mock_summary:
                    await run_sweep()

        mock_summary.assert_called_once_with(
            "u1", "✅ Daily monitoring finished. Checked 1 shop(s), no price changes."
        )

    async def test_price_change_sends_summary_with_change_count(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[_result("800")])):
            with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
                with patch("sweep.handler.send_notification", new_callable=AsyncMock) as mock_summary:
                    await run_sweep()

        mock_summary.assert_called_once_with(
            "u1", "✅ Daily monitoring finished. Checked 1 shop(s), 1 price change(s)."
        )

    async def test_scrape_error_sends_summary_with_issue_count(self, tables):
        create_item(_item())
        create_monitoring(_monitoring(price_amount="1000"))

        error_result = {"status": "ERROR", "error_message": "No price found"}
        with patch("sweep.handler.scrape_urls_batch", new=AsyncMock(return_value=[error_result])):
            with patch("sweep.handler.send_notification", new_callable=AsyncMock) as mock_summary:
                await run_sweep()

        mock_summary.assert_called_once_with(
            "u1", "✅ Daily monitoring finished. Checked 0 shop(s), no price changes, 1 issue(s)."
        )

    async def test_two_users_get_separate_summaries(self, tables):
        create_item(_item(item_id="i1", user_id="u1"))
        create_item(_item(item_id="i2", user_id="u2"))
        create_monitoring(_monitoring(shop_id="s1", item_id="i1", user_id="u1", price_amount="1000"))
        create_monitoring(_monitoring(shop_id="s1", item_id="i2", user_id="u2", price_amount="1000"))

        with patch(
            "sweep.handler.scrape_urls_batch",
            new=AsyncMock(return_value=[_result("800"), _result("1000")]),
        ):
            with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
                with patch("sweep.handler.send_notification", new_callable=AsyncMock) as mock_summary:
                    await run_sweep()

        assert mock_summary.call_count == 2
        calls = {call.args[0]: call.args[1] for call in mock_summary.call_args_list}
        assert calls["u1"] == "✅ Daily monitoring finished. Checked 1 shop(s), 1 price change(s)."
        assert calls["u2"] == "✅ Daily monitoring finished. Checked 1 shop(s), no price changes."
