import json
import time

import boto3
import pytest
from moto import mock_aws

from shared.db import delete_state, get_state, put_state
from shared.models import ConversationState, ConversationStep

TABLE_NAME = "conversation_state"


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
def conversation_table():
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


class TestPutGetCycle:
    def test_put_then_get_returns_state(self, conversation_table):
        state = ConversationState(
            telegram_user_id="u1",
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PS5"},
        )
        put_state(state)

        result = get_state("u1")
        assert result is not None
        assert result.telegram_user_id == "u1"
        assert result.step == ConversationStep.AWAITING_SHOP_URLS
        assert result.context == {"item_name": "PS5"}

    def test_get_returns_none_for_nonexistent(self, conversation_table):
        assert get_state("nonexistent") is None

    def test_put_overwrites_existing(self, conversation_table):
        put_state(ConversationState(telegram_user_id="u1", step=ConversationStep.AWAITING_SHOP_URLS))
        put_state(ConversationState(telegram_user_id="u1", step=ConversationStep.CONFIRMING_CREATE))

        result = get_state("u1")
        assert result.step == ConversationStep.CONFIRMING_CREATE

    def test_default_step_is_idle(self, conversation_table):
        put_state(ConversationState(telegram_user_id="u1"))
        result = get_state("u1")
        assert result.step == ConversationStep.IDLE

    def test_empty_context_round_trips(self, conversation_table):
        put_state(ConversationState(telegram_user_id="u1"))
        result = get_state("u1")
        assert result.context == {}


class TestDelete:
    def test_delete_removes_state(self, conversation_table):
        put_state(ConversationState(telegram_user_id="u1"))
        delete_state("u1")
        assert get_state("u1") is None

    def test_delete_idempotent(self, conversation_table):
        delete_state("nonexistent")


class TestTTL:
    def test_ttl_set_approximately_1800s_from_now(self, conversation_table):
        before = int(time.time())
        put_state(ConversationState(telegram_user_id="u1"))
        after = int(time.time())

        raw = conversation_table.get_item(Key={"telegram_user_id": "u1"}).get("Item")
        ttl = int(raw["ttl"])
        assert before + 1800 <= ttl <= after + 1802

    def test_context_stored_as_json_string(self, conversation_table):
        put_state(ConversationState(telegram_user_id="u1", context={"key": "value", "num": 42}))

        raw = conversation_table.get_item(Key={"telegram_user_id": "u1"}).get("Item")
        assert isinstance(raw["context"], str)
        assert json.loads(raw["context"]) == {"key": "value", "num": 42}
