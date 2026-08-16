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

    def test_sqs_endpoint_default_is_none(self, monkeypatch):
        monkeypatch.delenv("SQS_ENDPOINT_URL", raising=False)
        from shared.config import Settings
        assert Settings().SQS_ENDPOINT_URL is None

    def test_retry_max_attempts_default(self, monkeypatch):
        monkeypatch.delenv("RETRY_MAX_ATTEMPTS", raising=False)
        from shared.config import Settings
        assert Settings().RETRY_MAX_ATTEMPTS == 10

    def test_parameter_name_defaults(self, monkeypatch):
        monkeypatch.delenv("BOT_TOKEN_PARAMETER_NAME", raising=False)
        monkeypatch.delenv("WEBHOOK_SECRET_TOKEN_PARAMETER_NAME", raising=False)
        monkeypatch.delenv("SCRAPER_AUTH_TOKEN_PARAMETER_NAME", raising=False)
        from shared.config import Settings

        settings = Settings(_env_file=None)
        assert settings.BOT_TOKEN_PARAMETER_NAME == ""
        assert settings.WEBHOOK_SECRET_TOKEN_PARAMETER_NAME == ""
        assert settings.SCRAPER_AUTH_TOKEN_PARAMETER_NAME == ""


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


class TestSecretResolution:
    def test_direct_values_take_precedence(self, monkeypatch):
        monkeypatch.setenv("BOT_TOKEN", "direct-token")
        monkeypatch.setenv("BOT_TOKEN_PARAMETER_NAME", "/test/bot-token")
        from shared.config import Settings, _resolve_secret

        assert _resolve_secret("direct-token", Settings().BOT_TOKEN_PARAMETER_NAME, "BOT_TOKEN") == "direct-token"

    def test_reads_and_caches_ssm_parameter(self, monkeypatch):
        from shared import config

        config.get_ssm_parameter.cache_clear()
        calls = []

        class FakeSsmClient:
            def get_parameter(self, Name, WithDecryption):
                calls.append((Name, WithDecryption))
                return {"Parameter": {"Value": "ssm-token"}}

        monkeypatch.setattr("boto3.client", lambda service_name: FakeSsmClient())
        assert config.get_ssm_parameter("/test/bot-token") == "ssm-token"
        assert config.get_ssm_parameter("/test/bot-token") == "ssm-token"
        assert calls == [("/test/bot-token", True)]

    def test_missing_secret_configuration_raises(self):
        from shared.config import _resolve_secret

        with pytest.raises(RuntimeError, match="BOT_TOKEN or BOT_TOKEN_PARAMETER_NAME must be set"):
            _resolve_secret("", "", "BOT_TOKEN")
