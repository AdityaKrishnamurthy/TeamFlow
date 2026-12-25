from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-change-me-before-production"


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and .env files."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TeamFlow"
    app_version: str = "0.1.0"
    environment: str = "development"

    database_url: str = "postgresql+asyncpg://teamflow:teamflow@localhost:5432/teamflow"
    database_url_unpooled: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = DEV_JWT_SECRET
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = True
    # "none" is needed when the frontend and API are on different sites
    # (for example vercel.app + onrender.com); "lax" works under one domain.
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_path: str = "/auth"
    login_fail_limit: int = 5
    login_fail_window_seconds: int = 300
    rate_limit_auth_per_minute: int = 10
    rate_limit_write_per_minute: int = 120
    rate_limit_read_per_minute: int = 600
    max_request_body_bytes: int = 1_048_576
    # Proxies in front of the API that append to X-Forwarded-For (Render: 1).
    trusted_proxy_hops: int = 1
    # Run the outbox relay inside the API process instead of a separate arq
    # worker (needed on hosts without background workers, such as Render free).
    outbox_relay_in_process: bool = False
    outbox_sweep_seconds: float = 30.0

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_from: str = "noreply@teamflow.local"

    frontend_url: str = "http://localhost:3000"
    admin_emails: str = ""

    @model_validator(mode="after")
    def _check_production(self) -> "Settings":
        """Refuse unsafe settings in production instead of failing silently."""
        weak_secret = self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32
        if self.environment == "production" and weak_secret:
            raise ValueError("JWT_SECRET must be a random value of 32+ characters in production")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("COOKIE_SAMESITE=none requires COOKIE_SECURE=true")
        return self

    @property
    def admin_email_set(self) -> set[str]:
        """Return normalized admin email addresses permitted to manage dead-lettered outbox rows."""
        return {item.strip().lower() for item in self.admin_emails.split(",") if item.strip()}


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
