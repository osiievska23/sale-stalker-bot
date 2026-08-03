import boto3
import pytest
from moto import mock_aws

from shared.db import get_or_create_shop_by_domain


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
def table():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        t = ddb.create_table(
            TableName="shops",
            AttributeDefinitions=[{"AttributeName": "domain", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "domain", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield t


class TestGetOrCreateShopByDomain:
    def test_creates_entry_for_new_domain(self, table):
        shop_id = get_or_create_shop_by_domain("citrus.ua", "Citrus")

        item = table.get_item(Key={"domain": "citrus.ua"}).get("Item")
        assert item is not None
        assert item["shop_id"] == shop_id
        assert item["shop_name"] == "Citrus"

    def test_returns_stable_id_on_second_call(self, table):
        id1 = get_or_create_shop_by_domain("citrus.ua", "Citrus")
        id2 = get_or_create_shop_by_domain("citrus.ua", "Citrus")

        assert id1 == id2

    def test_different_domains_get_different_ids(self, table):
        id_citrus = get_or_create_shop_by_domain("citrus.ua", "Citrus")
        id_rozetka = get_or_create_shop_by_domain("rozetka.com.ua", "Rozetka")

        assert id_citrus != id_rozetka

    def test_returned_id_is_uuid_string(self, table):
        import uuid
        shop_id = get_or_create_shop_by_domain("citrus.ua", "Citrus")
        parsed = uuid.UUID(shop_id)
        assert str(parsed) == shop_id

    def test_second_item_in_same_shop_reuses_shop_id(self, table):
        """Core regression: two monitorings from citrus.ua share one shop_id."""
        id_for_item_a = get_or_create_shop_by_domain("citrus.ua", "Citrus")
        id_for_item_b = get_or_create_shop_by_domain("citrus.ua", "Citrus")

        assert id_for_item_a == id_for_item_b
        assert table.scan()["Count"] == 1
