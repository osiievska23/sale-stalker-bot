import pytest


class TestSettingsDefaults:
    def test_scrape_concurrency_default(self, monkeypatch):
        monkeypatch.delenv("SCRAPE_CONCURRENCY", raising=False)
        from shared.config import Settings
        assert Settings().SCRAPE_CONCURRENCY == 10

    def test_cooldown_default(self, monkeypatch):
        monkeypatch.delenv("MANUAL_CHECK_COOLDOWN_MINUTES", raising=False)
        from shared.config import Settings
        assert Settings().MANUAL_CHECK_COOLDOWN_MINUTES == 10

    def test_dynamodb_endpoint_default_is_none(self, monkeypatch):
        monkeypatch.delenv("DYNAMODB_ENDPOINT", raising=False)
        from shared.config import Settings
        assert Settings().DYNAMODB_ENDPOINT is None

    def test_table_prefix_default(self, monkeypatch):
        monkeypatch.delenv("DYNAMODB_TABLE_PREFIX", raising=False)
        from shared.config import Settings
        assert Settings().DYNAMODB_TABLE_PREFIX == ""

    def test_kafka_security_protocol_default(self, monkeypatch):
        monkeypatch.delenv("KAFKA_SECURITY_PROTOCOL", raising=False)
        from shared.config import Settings
        assert Settings().KAFKA_SECURITY_PROTOCOL == "PLAINTEXT"

    def test_retry_max_attempts_default(self, monkeypatch):
        monkeypatch.delenv("RETRY_MAX_ATTEMPTS", raising=False)
        from shared.config import Settings
        assert Settings().RETRY_MAX_ATTEMPTS == 10


class TestSettingsOverrides:
    def test_dynamodb_endpoint_override(self, monkeypatch):
        monkeypatch.setenv("DYNAMODB_ENDPOINT", "http://localhost:8000")
        from shared.config import Settings
        assert Settings().DYNAMODB_ENDPOINT == "http://localhost:8000"

    def test_scrape_concurrency_override(self, monkeypatch):
        monkeypatch.setenv("SCRAPE_CONCURRENCY", "5")
        from shared.config import Settings
        assert Settings().SCRAPE_CONCURRENCY == 5

    def test_cooldown_override(self, monkeypatch):
        monkeypatch.setenv("MANUAL_CHECK_COOLDOWN_MINUTES", "30")
        from shared.config import Settings
        assert Settings().MANUAL_CHECK_COOLDOWN_MINUTES == 30

    def test_table_prefix_override(self, monkeypatch):
        monkeypatch.setenv("DYNAMODB_TABLE_PREFIX", "dev_")
        from shared.config import Settings
        assert Settings().DYNAMODB_TABLE_PREFIX == "dev_"
