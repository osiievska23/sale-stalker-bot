from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    BOT_TOKEN: str = ""
    WEBHOOK_SECRET_TOKEN: str = ""
    DYNAMODB_ENDPOINT: str | None = None
    DYNAMODB_TABLE_PREFIX: str = ""
    SCRAPE_CONCURRENCY: int = 10
    MANUAL_CHECK_COOLDOWN_MINUTES: int = 10
    AWS_LAMBDA_FUNCTION_NAME: str = "local"
    DAILY_MONITOR_FUNCTION_NAME: str = ""


settings = Settings()
