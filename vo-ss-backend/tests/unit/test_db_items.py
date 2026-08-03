from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

from shared.db import create_item, delete_item, get_item, get_items_for_user, update_item
from shared.models import Item

TABLE_NAME = "items"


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
def items_table():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        ddb.create_table(
            TableName=TABLE_NAME,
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
        yield ddb.Table(TABLE_NAME)


class TestCreateItem:
    def test_creates_record(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PlayStation 5"))

        result = items_table.get_item(Key={"telegram_user_id": "u1", "item_id": "i1"}).get("Item")
        assert result is not None
        assert result["name"] == "PlayStation 5"
        assert result["telegram_user_id"] == "u1"

    def test_sets_created_at_and_updated_at(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))

        result = items_table.get_item(Key={"telegram_user_id": "u1", "item_id": "i1"}).get("Item")
        assert "created_at" in result
        assert "updated_at" in result

    def test_preserves_provided_created_at(self, items_table):
        t = datetime(2024, 1, 1, tzinfo=timezone.utc)
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5", created_at=t))

        result = items_table.get_item(Key={"telegram_user_id": "u1", "item_id": "i1"}).get("Item")
        assert result["created_at"] == t.isoformat()


class TestGetItemsForUser:
    def test_returns_only_user_items(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="Item 1"))
        create_item(Item(item_id="i2", telegram_user_id="u1", name="Item 2"))
        create_item(Item(item_id="i3", telegram_user_id="u2", name="Item 3"))

        result = get_items_for_user("u1")
        assert len(result) == 2
        assert {r.item_id for r in result} == {"i1", "i2"}

    def test_returns_empty_list_for_unknown_user(self, items_table):
        assert get_items_for_user("nobody") == []

    def test_returns_correct_model(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))
        result = get_items_for_user("u1")
        assert isinstance(result[0], Item)
        assert result[0].name == "PS5"


class TestGetItem:
    def test_returns_none_for_nonexistent(self, items_table):
        assert get_item("u1", "nonexistent") is None

    def test_returns_correct_model(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))
        result = get_item("u1", "i1")
        assert result is not None
        assert result.item_id == "i1"
        assert result.name == "PS5"

    def test_does_not_cross_users(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))
        assert get_item("u2", "i1") is None


class TestUpdateItem:
    def test_updates_name(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="Old Name"))
        update_item(Item(item_id="i1", telegram_user_id="u1", name="New Name"))

        result = get_item("u1", "i1")
        assert result.name == "New Name"

    def test_updates_last_manual_check_at(self, items_table):
        t = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))
        update_item(Item(item_id="i1", telegram_user_id="u1", name="PS5", last_manual_check_at=t))

        result = get_item("u1", "i1")
        assert result.last_manual_check_at is not None

    def test_omitting_last_manual_check_at_leaves_field_absent(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))
        update_item(Item(item_id="i1", telegram_user_id="u1", name="Updated"))

        raw = items_table.get_item(Key={"telegram_user_id": "u1", "item_id": "i1"}).get("Item")
        assert "last_manual_check_at" not in raw


class TestDeleteItem:
    def test_deletes_record(self, items_table):
        create_item(Item(item_id="i1", telegram_user_id="u1", name="PS5"))
        delete_item("u1", "i1")
        assert get_item("u1", "i1") is None

    def test_idempotent(self, items_table):
        delete_item("u1", "nonexistent")
