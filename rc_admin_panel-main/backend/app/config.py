"""Process configuration from environment / .env (secrets live here, never in the DB)."""
from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

log = logging.getLogger("app.config")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'driver_test.db').as_posix()}"
    device_key: str = ""
    jwt_secret: str = ""
    jwt_expire_hours: int = 12
    admin_email: str = ""
    admin_password: str = ""
    cors_origins: str = ""  # comma separated; empty = same-origin only

    # The single track this kiosk drives (contract: device_id).
    track_device_id: str = "track-1"

    # Device protocol timings
    ack_timeout_s: float = 5.0
    device_online_s: float = 6.0
    long_poll_max_s: float = 25.0
    # A session the device has clearly left (IDLE / other session) for this long
    # is closed as "abandoned" (attempt stays used, no score).
    abandon_grace_s: float = 20.0

    # Rate limits per client IP, requests per minute
    rate_limit_check_per_min: int = 30
    rate_limit_sessions_per_min: int = 10

    auto_migrate: bool = True
    frontend_dist: str = str(PROJECT_DIR / "frontend" / "dist")
    log_level: str = "INFO"

    # Seconds between device health checks (online/offline, abandoned sessions)
    monitor_interval_s: float = Field(default=1.0, gt=0)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def resolved_jwt_secret(self) -> str:
        if not self.jwt_secret:
            # Dev convenience only: tokens die with the process.
            self.jwt_secret = secrets.token_urlsafe(48)
            log.warning("JWT_SECRET not set - using a random per-process secret")
        return self.jwt_secret


@lru_cache
def get_settings() -> Settings:
    return Settings()
