"""Application settings.

Every value can be set through an environment variable or the repo-root ``.env`` file,
and every value has a default so the app starts with no configuration at all.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

REPO_ROOT = Path(__file__).resolve().parents[3]

LLMProvider = Literal["ollama", "anthropic", "openai_compat"]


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
    llm_temperature: float = Field(default=0.0, ge=0, le=2)
    llm_timeout_seconds: float = Field(default=120, gt=0)
    llm_max_repair_attempts: int = Field(default=1, ge=0, le=3)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:3b"
    ollama_num_ctx: int = Field(default=8192, ge=2048)
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_base_url: str = "https://api.anthropic.com"
    openai_compat_base_url: str = "https://api.openai.com/v1"
    openai_compat_api_key: SecretStr = SecretStr("")
    openai_compat_model: str = ""

    # Onboarding
    secret_key: SecretStr = SecretStr("")
    local_user: str = Field(default="local", pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    upload_max_mb: int = Field(default=100, gt=0, le=2048)

    # Retrieval (RAG)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    data_dir: Path = REPO_ROOT / "data"
    examples_dir: Path = REPO_ROOT / "examples"
    retrieval_top_tables: int = Field(default=4, ge=1, le=20)
    retrieval_top_examples: int = Field(default=3, ge=0, le=10)
    schema_sample_values: bool = True
    schema_max_distinct_values: int = Field(default=50, ge=1, le=500)

    @field_validator("data_dir", "examples_dir")
    @classmethod
    def _relative_to_repo_root(cls, value: Path) -> Path:
        """Relative paths (``DATA_DIR=data``) mean "inside the repo", wherever the app runs."""
        return value if value.is_absolute() else REPO_ROOT / value

    @property
    def cors_origin_list(self) -> list[str]:
        """Return ``CORS_ORIGINS`` split on commas, with blanks removed."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def embedding_cache_dir(self) -> Path:
        """Where the embedding model is downloaded to (once)."""
        return self.data_dir / "models"

    @property
    def vector_store_dir(self) -> Path:
        """Where the Chroma index is persisted."""
        return self.data_dir / "chroma"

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
