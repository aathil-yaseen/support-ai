"""Application settings, loaded from environment variables (and an optional .env file)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0000000000"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "SupportAI"
    log_level: str = "INFO"
    log_json: bool | None = None  # default: JSON in production, console elsewhere

    # Database: the API connects as a non-owner role so row-level security applies.
    database_url: str = (
        "postgresql+asyncpg://supportai_app:supportai_app_local@localhost:5432/supportai_v2"
    )
    # Migrations run as the schema owner.
    migration_database_url: str = (
        "postgresql+asyncpg://supportai_owner:supportai_owner_local@localhost:5432/supportai_v2"
    )
    app_db_role: str = "supportai_app"

    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_ttl_days: int = Field(default=30, ge=1, le=90)
    refresh_reuse_grace_seconds: int = Field(default=20, ge=0, le=120)
    password_reset_ttl_minutes: int = 30
    invitation_ttl_days: int = 7
    cookie_secure: bool | None = None  # default: True in production

    # Web
    web_base_url: str = "http://localhost:3000"
    cors_origins: list[str] = ["http://localhost:3000"]
    expose_docs: bool | None = None  # default: True outside production
    trust_forwarded_for: bool = False  # set True only behind a proxy you control

    # Email
    email_backend: Literal["console", "smtp", "memory"] = "console"
    email_from: str = "SupportAI <no-reply@supportai.local>"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False

    rate_limit_enabled: bool = True

    # Tickets
    auto_close_days: int = Field(default=7, ge=1, le=90)  # resolved -> closed after this long
    portal_verify_ttl_hours: int = 24

    # Files: local disk storage (an S3-compatible backend is added for production deploys).
    file_storage_dir: str = "var/files"
    max_upload_mb: int = Field(default=15, ge=1, le=100)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def docs_enabled(self) -> bool:
        return self.expose_docs if self.expose_docs is not None else not self.is_production

    @property
    def secure_cookies(self) -> bool:
        return self.cookie_secure if self.cookie_secure is not None else self.is_production

    @property
    def json_logs(self) -> bool:
        return self.log_json if self.log_json is not None else self.is_production

    @model_validator(mode="after")
    def _check_production_safety(self) -> Settings:
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters (or left unset locally)")
        if self.is_production:
            if secret == DEV_JWT_SECRET:
                raise ValueError("JWT_SECRET must be set to a random value of at least 32 chars")
            if not self.secure_cookies:
                raise ValueError("COOKIE_SECURE cannot be false in production")
            if self.email_backend == "memory":
                raise ValueError("EMAIL_BACKEND=memory is for tests only")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
