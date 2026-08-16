from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

from shared.config import settings
from shared.scrape_retry_schema import ScrapeRetryMessage
from shared.sqs_producer import enqueue_dead_letter, enqueue_retry


@pytest.fixture(autouse=True)
def aws_credentials(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "test")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "test")
    monkeypatch.delenv("SQS_ENDPOINT_URL", raising=False)


@pytest.fixture()
def queues(monkeypatch):
    with mock_aws():
        sqs = boto3.client("sqs", region_name="us-east-1")
        retry_url = sqs.create_queue(QueueName="scrape-retry-requests")["QueueUrl"]
        dlq_url = sqs.create_queue(QueueName="scrape-retry-dead-letter")["QueueUrl"]
        monkeypatch.setattr(settings, "SQS_RETRY_QUEUE_URL", retry_url)
        monkeypatch.setattr(settings, "SQS_DEAD_LETTER_QUEUE_URL", dlq_url)
        yield sqs, retry_url, dlq_url


def _message(**overrides):
    defaults = dict(
        item_id="i1",
        shop_id="s1",
        telegram_user_id="u1",
        item_name="PS5",
        shop_name="Shop",
        product_url="https://example.com/p",
        reason="manual_check",
        first_enqueued_at=datetime.now(timezone.utc),
    )
    defaults.update(overrides)
    return ScrapeRetryMessage(**defaults)


class TestEnqueueRetry:
    async def test_sends_message_to_retry_queue(self, queues):
        sqs, retry_url, _ = queues
        await enqueue_retry(_message())

        resp = sqs.receive_message(QueueUrl=retry_url, MaxNumberOfMessages=1)
        received = resp.get("Messages", [])
        assert len(received) == 1
        body = ScrapeRetryMessage.model_validate_json(received[0]["Body"])
        assert body.item_id == "i1"
        assert body.shop_id == "s1"

    async def test_respects_delay_seconds(self, queues):
        sqs, retry_url, _ = queues
        await enqueue_retry(_message(), delay_seconds=5)

        # A delayed message isn't immediately visible.
        resp = sqs.receive_message(QueueUrl=retry_url, MaxNumberOfMessages=1)
        assert resp.get("Messages", []) == []


class TestEnqueueDeadLetter:
    async def test_sends_message_to_dead_letter_queue(self, queues):
        sqs, _, dlq_url = queues
        await enqueue_dead_letter(_message(attempt_count=10))

        resp = sqs.receive_message(QueueUrl=dlq_url, MaxNumberOfMessages=1)
        received = resp.get("Messages", [])
        assert len(received) == 1
        body = ScrapeRetryMessage.model_validate_json(received[0]["Body"])
        assert body.attempt_count == 10
