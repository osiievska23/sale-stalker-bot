from decimal import Decimal

import boto3
import pytest
from moto import mock_aws

from shared.db import (
    create_item,
    create_shop,
    delete_shop,
    get_all_shops_for_user,
    get_shops_for_item,
    update_shop,
)
from shared.models import AvailabilityStatus, Item, Price, Shop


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
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "GSI1-item_id",
                    "KeySchema": [{"AttributeName": "item_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        )
        ddb.create_table(
            TableName="shops",
            AttributeDefinitions=[
                {"AttributeName": "item_id", "AttributeType": "S"},
                {"AttributeName": "shop_id", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "item_id", "KeyType": "HASH"},
                {"AttributeName": "shop_id", "KeyType": "RANGE"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield ddb.Table("items"), ddb.Table("shops")


def _shop(shop_id="s1", item_id="i1", shop_name="Rozetka", product_url="https://rozetka.com.ua/ps5", **kwargs):
    return Shop(shop_id=shop_id, item_id=item_id, shop_name=shop_name, product_url=product_url, **kwargs)


class TestCreateShop:
    def test_creates_record(self, tables):
        _, shops_table = tables
        create_shop(_shop())

        result = shops_table.get_item(Key={"item_id": "i1", "shop_id": "s1"}).get("Item")
        assert result is not None
        assert result["shop_name"] == "Rozetka"
        assert result["product_url"] == "https://rozetka.com.ua/ps5"

    def test_stores_price_as_decimal(self, tables):
        _, shops_table = tables
        create_shop(_shop(current_price=Price(amount=Decimal("1999.99"), currency="UAH")))

        raw = shops_table.get_item(Key={"item_id": "i1", "shop_id": "s1"}).get("Item")
        assert isinstance(raw["current_price"]["amount"], Decimal)
        assert raw["current_price"]["amount"] == Decimal("1999.99")

    def test_sets_created_at(self, tables):
        _, shops_table = tables
        create_shop(_shop())

        raw = shops_table.get_item(Key={"item_id": "i1", "shop_id": "s1"}).get("Item")
        assert "created_at" in raw

    def test_stores_availability_status_as_string(self, tables):
        _, shops_table = tables
        create_shop(_shop(availability_status=AvailabilityStatus.IN_STOCK))

        raw = shops_table.get_item(Key={"item_id": "i1", "shop_id": "s1"}).get("Item")
        assert raw["availability_status"] == "IN_STOCK"


class TestGetShopsForItem:
    def test_returns_shops_for_item(self, tables):
        create_shop(_shop("s1", "i1"))
        create_shop(_shop("s2", "i1"))
        create_shop(_shop("s3", "i2"))

        result = get_shops_for_item("i1")
        assert len(result) == 2
        assert {s.shop_id for s in result} == {"s1", "s2"}

    def test_returns_empty_list_for_unknown_item(self, tables):
        assert get_shops_for_item("nonexistent") == []

    def test_returns_correct_model(self, tables):
        create_shop(_shop(current_price=Price(amount=Decimal("500"), currency="UAH")))
        result = get_shops_for_item("i1")
        assert isinstance(result[0], Shop)
        assert result[0].current_price.amount == Decimal("500")
        assert result[0].current_price.currency == "UAH"


class TestGetAllShopsForUser:
    def test_returns_tuples_across_multiple_items(self, tables):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="Item A"))
        create_item(Item(item_id="i2", telegram_user_id="u1", name="Item B"))
        create_item(Item(item_id="i3", telegram_user_id="u2", name="Item C"))
        create_shop(_shop("s1", "i1", product_url="https://shop.com/a"))
        create_shop(_shop("s2", "i2", product_url="https://shop.com/b"))
        create_shop(_shop("s3", "i3", product_url="https://shop.com/c"))

        result = get_all_shops_for_user("u1")
        assert len(result) == 2
        assert {t[2] for t in result} == {"https://shop.com/a", "https://shop.com/b"}
        assert {t[1] for t in result} == {"Item A", "Item B"}
        assert {t[0] for t in result} == {"i1", "i2"}

    def test_returns_empty_for_user_with_no_items(self, tables):
        assert get_all_shops_for_user("nobody") == []

    def test_tuple_format_is_item_id_name_url(self, tables):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="My Item"))
        create_shop(_shop("s1", "i1", product_url="https://example.com/p"))

        result = get_all_shops_for_user("u1")
        item_id, item_name, product_url = result[0]
        assert item_id == "i1"
        assert item_name == "My Item"
        assert product_url == "https://example.com/p"


class TestUpdateShop:
    def test_updates_shop_name(self, tables):
        create_shop(_shop(shop_name="Old Name"))
        update_shop(_shop(shop_name="New Name"))

        result = get_shops_for_item("i1")[0]
        assert result.shop_name == "New Name"

    def test_updates_price(self, tables):
        create_shop(_shop())
        update_shop(_shop(current_price=Price(amount=Decimal("999"), currency="UAH")))

        result = get_shops_for_item("i1")[0]
        assert result.current_price is not None
        assert result.current_price.amount == Decimal("999")

    def test_updates_availability_status(self, tables):
        create_shop(_shop())
        update_shop(_shop(availability_status=AvailabilityStatus.OUT_OF_STOCK))

        result = get_shops_for_item("i1")[0]
        assert result.availability_status == AvailabilityStatus.OUT_OF_STOCK


class TestDeleteShop:
    def test_deletes_correct_shop(self, tables):
        create_shop(_shop("s1"))
        create_shop(_shop("s2"))
        delete_shop("i1", "s1")

        result = get_shops_for_item("i1")
        assert len(result) == 1
        assert result[0].shop_id == "s2"

    def test_idempotent(self, tables):
        delete_shop("i1", "nonexistent")
