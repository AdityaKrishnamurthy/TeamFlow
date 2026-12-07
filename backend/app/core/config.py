from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "dev-only-secret-change-me-before-production"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = True
    login_fail_limit: int = 5
    login_fail_window_seconds: int = 300
    rate_limit_auth_per_minute: int = 10
    rate_limit_write_per_minute: int = 120
    rate_limit_read_per_minute: int = 600
    max_request_body_bytes: int = 1_048_576

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_from: str = "noreply@teamflow.local"

    frontend_url: str = "http://localhost:3000"
    admin_emails: str = ""

    @property
    def admin_email_set(self) -> set[str]:
        """Return normalized admin email addresses permitted to manage dead-lettered outbox rows."""
        return {item.strip().lower() for item in self.admin_emails.split(",") if item.strip()}


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
