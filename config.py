from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_token: str
    default_lat: float = 51.80
    default_lon: float = 55.10
    db_path: str = "data/bot.db"
    utility_check_interval_minutes: int = 30
    steam_min_discount: int = 50
    steam_max_items: int = 12
    steam_cc: str = "ru"
    steam_digest_hour: int = 12
    steam_digest_minute: int = 0

    @field_validator("telegram_token", mode="before")
    @classmethod
    def strip_token(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value


settings = Settings()
