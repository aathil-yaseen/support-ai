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

    # Knowledge base. Embeddings run locally with fastembed (ONNX on CPU); the model is
    # downloaded from Hugging Face into embedding_cache_dir the first time it is used.
    # "hashing" is a deterministic stand-in used only by the automated tests.
    embedding_backend: Literal["fastembed", "hashing"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = "var/models"
    knowledge_max_upload_mb: int = Field(default=20, ge=1, le=100)
    # Search. Results below the minimum scores are dropped; the defaults come from the retrieval
    # eval (backend/eval/RESULTS.md). Re-ranking with a cross-encoder is optional (off by
    # default: it did not improve ranking on the eval and adds ~1 s per query on CPU); set
    # RERANK_MODEL=Xenova/ms-marco-MiniLM-L-6-v2 to turn it on.
    rerank_model: str = ""
    search_min_similarity: float = Field(default=0.65, ge=0, le=1)
    search_min_rerank_score: float = -9.0

    # AI features (OpenAI, Responses API). Without an API key every AI feature reports "not
    # configured" and everything else keeps working. Each feature's model can be changed, for
    # example to gpt-6-luna for cheap, high-volume triage.
    openai_api_key: SecretStr | None = None
    ai_model_triage: str = "gpt-6.2-sol"
    ai_model_summary: str = "gpt-6.2-sol"
    ai_model_draft: str = "gpt-6.2-sol"
    ai_model_chat: str = "gpt-6.2-sol"
    # Tokens one workspace may use per UTC day across all AI features (0 = no limit).
    ai_daily_token_budget: int = Field(default=2_000_000, ge=0)
    ai_timeout_seconds: float = Field(default=90, ge=5, le=600)
    # Similar tickets: minimum cosine similarity between ticket embeddings.
    similar_ticket_min_similarity: float = Field(default=0.75, ge=0, le=1)

    @property
    def ai_configured(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.get_secret_value())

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
        if self.embedding_backend == "hashing" and self.app_env != "test":
            raise ValueError("EMBEDDING_BACKEND=hashing is for automated tests only")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
