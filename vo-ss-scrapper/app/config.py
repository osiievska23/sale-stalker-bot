from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    SCRAPER_AUTH_TOKEN: str = ""
    SCRAPE_CONCURRENCY: int = 10


settings = Settings()
