from __future__ import annotations

from decimal import Decimal
from unittest.mock import ANY, AsyncMock, patch

import boto3
import pytest
from moto import mock_aws

from monitoring.apply_result import apply_scrape_result
from monitoring.price_diff import ChangeType
from shared.db import create_monitoring, get_monitorings_for_item
from shared.models import AvailabilityStatus, Monitoring, Price
from shared.scraper_client import ScrapedProduct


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
    return ScrapedProduct(shop_name="TestShop", product_name="Test Product", price=price, availability=availability)


class TestPriceChanged:
    async def test_update_monitoring_stores_new_price(self, tables):
        monitoring = _monitoring(price_amount="1000")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
            await apply_scrape_result(monitoring, "PlayStation 5", _scraped("800"))

        updated = get_monitorings_for_item("i1")[0]
        assert updated.current_price.amount == Decimal("800")

    async def test_notification_sent_with_correct_user_id(self, tables):
        monitoring = _monitoring(price_amount="1000", user_id="u42")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock) as mock_notify:
            await apply_scrape_result(monitoring, "PlayStation 5", _scraped("800"))

        mock_notify.assert_called_once_with("u42", ANY)

    async def test_price_drop_notification_contains_drop_emoji(self, tables):
        monitoring = _monitoring(price_amount="1000")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock) as mock_notify:
            await apply_scrape_result(monitoring, "PlayStation 5", _scraped("800"))

        assert "📉" in mock_notify.call_args[0][1]

    async def test_price_up_notification_contains_up_emoji(self, tables):
        monitoring = _monitoring(price_amount="800")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock) as mock_notify:
            await apply_scrape_result(monitoring, "PlayStation 5", _scraped("1000"))

        assert "📈" in mock_notify.call_args[0][1]

    async def test_returns_change_type(self, tables):
        monitoring = _monitoring(price_amount="1000")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock):
            change = await apply_scrape_result(monitoring, "PlayStation 5", _scraped("800"))

        assert change == ChangeType.PRICE_DOWN


class TestNoChange:
    async def test_monitoring_not_updated_when_price_unchanged(self, tables):
        monitoring = _monitoring(price_amount="1000")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock) as mock_notify:
            change = await apply_scrape_result(monitoring, "PlayStation 5", _scraped("1000"))

        mock_notify.assert_not_called()
        assert change == ChangeType.NO_CHANGE

    async def test_no_notification_when_price_unchanged(self, tables):
        monitoring = _monitoring(price_amount="500")
        create_monitoring(monitoring)

        with patch("monitoring.apply_result.send_notification", new_callable=AsyncMock) as mock_notify:
            await apply_scrape_result(monitoring, "PlayStation 5", _scraped("500"))

        mock_notify.assert_not_called()
