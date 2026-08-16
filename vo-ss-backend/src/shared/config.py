from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    BOT_TOKEN: str = ""
    WEBHOOK_SECRET_TOKEN: str = ""
    DYNAMODB_ENDPOINT: str | None = None
    DYNAMODB_TABLE_PREFIX: str = ""
    SCRAPE_CONCURRENCY: int = 10
    MANUAL_CHECK_COOLDOWN_MINUTES: int = 10

    SCRAPER_BASE_URL: str = ""
    SCRAPER_AUTH_TOKEN: str = ""
    SCRAPER_HTTP_TIMEOUT_SECONDS: float = 60.0
    SCRAPER_BATCH_HTTP_TIMEOUT_SECONDS: float = 90.0

    SQS_RETRY_QUEUE_URL: str = ""
    SQS_DEAD_LETTER_QUEUE_URL: str = ""
    SQS_ENDPOINT_URL: str | None = None
    AWS_DEFAULT_REGION: str = "us-east-1"
    RETRY_MAX_ATTEMPTS: int = 10


settings = Settings()
