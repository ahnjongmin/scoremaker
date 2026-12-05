from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_SECRET = "dev-only-insecure-secret-change-me-0123456789"  # noqa: S105 - rejected in production


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://scoremaker:scoremaker@localhost:5432/scoremaker"
    redis_url: str = "redis://localhost:6379/0"
    storage_dir: str = "./var/storage"

    jwt_secret: str = _DEV_SECRET
    access_token_ttl_minutes: int = 720
    cookie_secure: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # "mock": projects without an audio analysis fall back to the labelled MOCK arrangement (dev/test only);
    # "none": no fallback (409 NO_ANALYSIS). With an analysis, the real arrangement engine always runs (Phase 3).
    pipeline_profile: Literal["mock", "none"] = "mock"
    mock_step_delay_s: float = 0.8
    celery_eager: bool = False
    # Phase 2: real audio analysis runs on a separate queue served by the ML worker image.
    # "disabled" = the API refuses analysis requests (e.g. a deployment without the ML worker).
    analysis_profile: Literal["production", "disabled"] = "production"
    analysis_separation_model: str = "htdemucs"
    analysis_workdir: str = "./var/analysis-tmp"

    max_upload_mb: int = 50
    max_duration_s: int = 480
    max_projects_per_user: int = 200
    seed_instruments_on_startup: bool = True

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.app_env == "production":
            if self.jwt_secret == _DEV_SECRET or len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be set to a random value of >= 32 chars in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
