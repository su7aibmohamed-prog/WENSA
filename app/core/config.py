"""Application configuration loaded from environment variables (.env supported)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Telegram ---
    bot_token: SecretStr = Field(..., description="Bot token from @BotFather")
    admin_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)
    # Optional: self-hosted Telegram Bot API server (https://github.com/tdlib/telegram-bot-api).
    telegram_api_url: str | None = None

    # --- Infrastructure ---
    database_url: str = "postgresql+asyncpg://wensa:wensa@localhost:5432/wensa"
    redis_url: str = "redis://localhost:6379/0"
    use_redis_storage: bool = True

    # --- Channels (numeric -100... id or @public_username) ---
    main_channel_id: str | None = None
    confessions_channel_id: str | None = None
    opportunities_channel_id: str | None = None
    entertainment_channel_id: str | None = None

    # --- Behaviour ---
    timezone: str = "Africa/Khartoum"
    daily_post_hour: int = Field(default=9, ge=0, le=23)
    ad_ttl_days: int = Field(default=30, ge=1, le=365)
    environment: str = "production"
    log_level: str = "INFO"
    log_json: bool = True

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _parse_admin_ids(cls, v: object) -> list[int]:
        if v is None or v == "":
            return []
        if isinstance(v, int):
            return [v]
        if isinstance(v, str):
            parts = [p.strip() for p in v.replace(";", ",").split(",") if p.strip()]
            return [int(p) for p in parts]
        return [int(x) for x in v]  # type: ignore[union-attr]

    @field_validator(
        "main_channel_id",
        "confessions_channel_id",
        "opportunities_channel_id",
        "entertainment_channel_id",
        "telegram_api_url",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+asyncpg://" + v[len("postgresql://"):]
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
