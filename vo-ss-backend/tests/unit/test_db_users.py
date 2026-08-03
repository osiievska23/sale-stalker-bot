import os
from datetime import datetime, timezone
from unittest.mock import patch

import boto3
import pytest
from moto import mock_aws

from shared.db import get_user, upsert_user
from shared.models import User

TABLE_NAME = "users"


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
def users_table():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        ddb.create_table(
            TableName=TABLE_NAME,
            AttributeDefinitions=[
                {"AttributeName": "telegram_user_id", "AttributeType": "S"}
            ],
            KeySchema=[{"AttributeName": "telegram_user_id", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield ddb.Table(TABLE_NAME)


class TestGetUser:
    def test_returns_none_for_nonexistent_user(self, users_table):
        assert get_user("nonexistent") is None

    def test_returns_correct_user_model(self, users_table):
        user = User(telegram_user_id="42", username="bob", first_name="Bob")
        upsert_user(user)

        result = get_user("42")

        assert result is not None
        assert result.telegram_user_id == "42"
        assert result.username == "bob"
        assert result.first_name == "Bob"

    def test_returns_none_username_when_not_set(self, users_table):
        upsert_user(User(telegram_user_id="99"))
        result = get_user("99")
        assert result is not None
        assert result.username is None
        assert result.first_name is None


class TestUpsertUser:
    def test_creates_record_on_first_call(self, users_table):
        user = User(telegram_user_id="1", username="alice", first_name="Alice")
        upsert_user(user)

        item = users_table.get_item(Key={"telegram_user_id": "1"}).get("Item")
        assert item is not None
        assert item["telegram_user_id"] == "1"
        assert item["username"] == "alice"

    def test_registered_at_set_on_first_call(self, users_table):
        upsert_user(User(telegram_user_id="2", username="carol"))
        result = get_user("2")
        assert result.registered_at is not None

    def test_preserves_registered_at_on_subsequent_calls(self, users_table):
        t1 = datetime(2024, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
        t2 = datetime(2024, 1, 2, 12, 0, 0, tzinfo=timezone.utc)

        with patch("shared.db.datetime") as mock_dt:
            mock_dt.now.return_value = t1
            upsert_user(User(telegram_user_id="3", username="dave"))

        first = get_user("3")

        with patch("shared.db.datetime") as mock_dt:
            mock_dt.now.return_value = t2
            upsert_user(User(telegram_user_id="3", username="dave_v2"))

        second = get_user("3")

        assert second.registered_at == first.registered_at

    def test_updates_username_on_subsequent_calls(self, users_table):
        t1 = datetime(2024, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
        t2 = datetime(2024, 1, 2, 12, 0, 0, tzinfo=timezone.utc)

        with patch("shared.db.datetime") as mock_dt:
            mock_dt.now.return_value = t1
            upsert_user(User(telegram_user_id="4", username="eve"))

        with patch("shared.db.datetime") as mock_dt:
            mock_dt.now.return_value = t2
            upsert_user(User(telegram_user_id="4", username="eve_updated"))

        result = get_user("4")
        assert result.username == "eve_updated"

    def test_updates_last_seen_at_on_subsequent_calls(self, users_table):
        t1 = datetime(2024, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
        t2 = datetime(2024, 1, 2, 12, 0, 0, tzinfo=timezone.utc)

        with patch("shared.db.datetime") as mock_dt:
            mock_dt.now.return_value = t1
            upsert_user(User(telegram_user_id="5", username="frank"))

        first = get_user("5")

        with patch("shared.db.datetime") as mock_dt:
            mock_dt.now.return_value = t2
            upsert_user(User(telegram_user_id="5", username="frank"))

        second = get_user("5")

        assert second.last_seen_at > first.last_seen_at
