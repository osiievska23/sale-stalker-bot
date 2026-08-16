import boto3
import pytest
from moto import mock_aws

from retry_consumer.sqs_client import poll_batch
from shared.config import settings
from shared.scrape_retry_schema import ScrapeRetryMessage


@pytest.fixture(autouse=True)
def aws_credentials(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "test")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "test")
    monkeypatch.delenv("SQS_ENDPOINT_URL", raising=False)


@pytest.fixture()
def retry_queue(monkeypatch):
    with mock_aws():
        sqs = boto3.client("sqs", region_name="us-east-1")
        retry_url = sqs.create_queue(QueueName="scrape-retry-requests")["QueueUrl"]
        monkeypatch.setattr(settings, "SQS_RETRY_QUEUE_URL", retry_url)
        yield sqs, retry_url


def _send(sqs, queue_url, item_id):
    sqs.send_message(
        QueueUrl=queue_url,
        MessageBody=ScrapeRetryMessage(
            item_id=item_id,
            shop_id="s1",
            telegram_user_id="u1",
            item_name="PS5",
            shop_name="Shop",
            product_url="https://example.com/p",
            reason="manual_check",
            first_enqueued_at="2024-01-01T00:00:00+00:00",
        ).model_dump_json(),
    )


class TestPollBatch:
    async def test_returns_parsed_messages(self, retry_queue):
        sqs, retry_url = retry_queue
        _send(sqs, retry_url, "i1")
        _send(sqs, retry_url, "i2")

        messages = await poll_batch(timeout_ms=500)
        assert {m.item_id for m in messages} == {"i1", "i2"}

    async def test_deletes_messages_after_reading(self, retry_queue):
        sqs, retry_url = retry_queue
        _send(sqs, retry_url, "i1")

        await poll_batch(timeout_ms=500)
        second = await poll_batch(timeout_ms=500)
        assert second == []

    async def test_returns_empty_list_when_queue_is_empty(self, retry_queue):
        messages = await poll_batch(timeout_ms=500)
        assert messages == []

    async def test_paginates_beyond_single_receive_call(self, retry_queue):
        sqs, retry_url = retry_queue
        for i in range(15):
            _send(sqs, retry_url, f"i{i}")

        messages = await poll_batch(max_messages=200, timeout_ms=2000)
        assert len(messages) == 15

    async def test_skips_unparseable_messages(self, retry_queue):
        sqs, retry_url = retry_queue
        sqs.send_message(QueueUrl=retry_url, MessageBody="not valid json")
        _send(sqs, retry_url, "i1")

        messages = await poll_batch(timeout_ms=500)
        assert [m.item_id for m in messages] == ["i1"]
