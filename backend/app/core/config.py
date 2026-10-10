"""Application settings.

Every value can be set through an environment variable or the repo-root ``.env`` file,
and every value has a default so the app starts with no configuration at all.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

REPO_ROOT = Path(__file__).resolve().parents[3]

LLMProvider = Literal["ollama"]


class Settings(BaseSettings):
    """Typed view of the environment. Field names map to upper-case env vars."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173"

    # Demo database
    demo_db_host: str = "localhost"
    demo_db_port: int = 5433
    demo_db_name: str = "clothing_store"
    demo_db_reader_user: str = "easyquery_reader"
    demo_db_reader_password: SecretStr = SecretStr("change-me-reader")

    # Query execution
    query_timeout_seconds: int = Field(default=10, gt=0)
    query_row_limit: int = Field(default=500, gt=0)

    # LLM
    llm_provider: LLMProvider = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:3b"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return ``CORS_ORIGINS`` split on commas, with blanks removed."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def demo_db_reader_url(self) -> URL:
        """Build the SQLAlchemy URL for the read-only demo database account.

        ``URL.create`` escapes special characters in the password, and the returned
        object hides the password when printed.
        """
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.demo_db_reader_user,
            password=self.demo_db_reader_password.get_secret_value(),
            host=self.demo_db_host,
            port=self.demo_db_port,
            database=self.demo_db_name,
        )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once on first use."""
    return Settings()
