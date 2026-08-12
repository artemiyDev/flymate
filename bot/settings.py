from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings shared by the bot, API, and worker."""

    TG_TOKEN: str = Field(..., description="Telegram bot token")
    WEB_APP_URL: str = Field("https://flymate.run.place", description="Public HTTPS Mini App URL")
    TELEGRAM_AUTH_MAX_AGE_SECONDS: int = Field(86_400, ge=60)

    AVIASALES_API_TOKEN: str
    TRAVELPAYOUTS_MARKER: str = ""
    PRICE_CACHE_TTL_SECONDS: int = Field(600, ge=60, le=3600)
    WORKER_HEARTBEAT_TTL_SECONDS: int = Field(900, ge=120, le=3600)
    WORKER_LOOP_SECONDS: int = Field(60, ge=10, le=300)

    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432
    POSTGRES_TZ: str = "Europe/Istanbul"

    @property
    def DB_DSN(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    REDIS_PASSWORD: str = ""
    REDIS_HOST: str
    REDIS_PORT: int = 6379

    @property
    def REDIS_DSN(self) -> str:
        credentials = f":{self.REDIS_PASSWORD}@" if self.REDIS_PASSWORD else ""
        return f"redis://{credentials}{self.REDIS_HOST}:{self.REDIS_PORT}/0"

    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    FRONTEND_ORIGIN: str = "https://flymate.run.place"
    TIMEZONE: str = "Europe/Istanbul"
    LOG_LEVEL: str = "INFO"
    WORKER_LOG_FILE: str = "worker.log"
    DEBUG: bool = False

    INCIDENT_ALERT_BOT_TOKEN: str = ""
    INCIDENT_ALERT_CHAT_ID: str = ""
    INCIDENT_ALERT_THREAD_ID: int | None = None
    INCIDENT_ALERT_COOLDOWN_SECONDS: int = Field(900, ge=60, le=86_400)
    EDGE_MONITOR_URL: str = "https://flymate.run.place"
    EDGE_MONITOR_INTERVAL_SECONDS: int = Field(60, ge=15, le=3600)
    EDGE_MONITOR_FAILURE_THRESHOLD: int = Field(2, ge=1, le=10)
    EDGE_MONITOR_ALERT_AFTER_SECONDS: int = Field(45, ge=0, le=3600)
    EDGE_MONITOR_CERTIFICATE_WARNING_DAYS: int = Field(14, ge=3, le=45)

    model_config = SettingsConfigDict(
        env_file=("bot/.env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
