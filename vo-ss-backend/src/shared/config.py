from functools import lru_cache

import boto3
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    BOT_TOKEN: str = ""
    WEBHOOK_SECRET_TOKEN: str = ""
    BOT_TOKEN_PARAMETER_NAME: str = ""
    WEBHOOK_SECRET_TOKEN_PARAMETER_NAME: str = ""
    DYNAMODB_ENDPOINT: str | None = None
    DYNAMODB_TABLE_PREFIX: str = ""
    SCRAPE_CONCURRENCY: int = 10
    MANUAL_CHECK_COOLDOWN_MINUTES: int = 10

    SCRAPER_BASE_URL: str = ""
    SCRAPER_AUTH_TOKEN: str = ""
    SCRAPER_AUTH_TOKEN_PARAMETER_NAME: str = ""
    SCRAPER_HTTP_TIMEOUT_SECONDS: float = 60.0
    SCRAPER_BATCH_HTTP_TIMEOUT_SECONDS: float = 90.0

    SQS_RETRY_QUEUE_URL: str = ""
    SQS_DEAD_LETTER_QUEUE_URL: str = ""
    SQS_ENDPOINT_URL: str | None = None
    AWS_DEFAULT_REGION: str = "us-east-1"
    RETRY_MAX_ATTEMPTS: int = 10


settings = Settings()


@lru_cache(maxsize=16)
def get_ssm_parameter(name: str) -> str:
    """Read and cache a SecureString parameter for the Lambda lifetime."""

    response = boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)
    return response["Parameter"]["Value"]


def _resolve_secret(value: str, parameter_name: str, env_name: str) -> str:
    if value:
        return value
    if parameter_name:
        return get_ssm_parameter(parameter_name)
    raise RuntimeError(f"{env_name} or {env_name}_PARAMETER_NAME must be set")


def get_bot_token() -> str:
    return _resolve_secret(settings.BOT_TOKEN, settings.BOT_TOKEN_PARAMETER_NAME, "BOT_TOKEN")


def get_webhook_secret_token() -> str:
    return _resolve_secret(
        settings.WEBHOOK_SECRET_TOKEN,
        settings.WEBHOOK_SECRET_TOKEN_PARAMETER_NAME,
        "WEBHOOK_SECRET_TOKEN",
    )


def get_scraper_auth_token() -> str:
    return _resolve_secret(
        settings.SCRAPER_AUTH_TOKEN,
        settings.SCRAPER_AUTH_TOKEN_PARAMETER_NAME,
        "SCRAPER_AUTH_TOKEN",
    )
