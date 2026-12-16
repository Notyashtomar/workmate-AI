"""Runtime configuration. Secrets come from the environment, never from source."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent if (BACKEND_ROOT.parent / "frontend").exists() else BACKEND_ROOT


class Settings(BaseSettings):
    environment: str = "development"
    secret_key: str = "dev-only-change-me"
    token_encryption_key: str | None = None
    database_url: str = "postgresql+psycopg://workmate:workmate@localhost:5432/workmate"
    redis_url: str = "redis://localhost:6379/0"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    tavily_api_key: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://localhost:8000/api/integrations/google/callback"
    microsoft_client_id: str | None = None
    microsoft_client_secret: str | None = None
    microsoft_redirect_uri: str = "http://localhost:8000/api/integrations/microsoft/callback"
    slack_client_id: str | None = None
    slack_client_secret: str | None = None
    slack_redirect_uri: str = "http://localhost:8000/api/integrations/slack/callback"
    frontend_origin: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"
    cookie_secure: bool = False
    demo_seed: bool = True
    demo_user_password: str = "ChangeMe-Workmate-19"
    embedded_worker: bool = True
    storage_dir: str = ""
    access_token_minutes: int = 30
    refresh_token_days: int = 14
    max_upload_mb: int = 25
    task_timeout_seconds: int = 240
    tool_timeout_seconds: int = 90
    max_agent_retries: int = 2
    worker_poll_seconds: float = 1.5

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def storage_path(self) -> Path:
        if self.storage_dir:
            return Path(self.storage_dir)
        return REPO_ROOT / "data"

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.strip())

    @property
    def encryption_configured(self) -> bool:
        return bool(self.token_encryption_key and self.token_encryption_key.strip())


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.environment == "production" and settings.secret_key in {"dev-only-change-me", "replace-with-a-long-random-string"}:
        raise RuntimeError("SECRET_KEY must be set to a unique value when ENVIRONMENT=production.")
    return settings
