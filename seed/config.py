"""Seed settings, read from the same environment variables and ``.env`` as the backend."""

import re
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

REPO_ROOT = Path(__file__).resolve().parents[1]

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class SeedSettings(BaseSettings):
    """Connection details for the demo database and data-generation knobs."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    demo_db_host: str = "localhost"
    demo_db_port: int = 5433
    demo_db_name: str = "clothing_store"
    demo_db_admin_user: str = "easyquery_admin"
    demo_db_admin_password: SecretStr = SecretStr("change-me-admin")
    demo_db_reader_user: str = "easyquery_reader"
    demo_db_reader_password: SecretStr = SecretStr("change-me-reader")
    query_timeout_seconds: int = Field(default=10, gt=0)

    seed_random_seed: int = 42
    seed_scale: float = Field(default=1.0, gt=0, le=20)

    @field_validator("demo_db_reader_user")
    @classmethod
    def _valid_role_name(cls, value: str) -> str:
        if not _ROLE_NAME.match(value):
            msg = "DEMO_DB_READER_USER must be lowercase letters, digits and underscores"
            raise ValueError(msg)
        return value

    def admin_url(self) -> URL:
        """SQLAlchemy URL for the owner account that creates and loads tables."""
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.demo_db_admin_user,
            password=self.demo_db_admin_password.get_secret_value(),
            host=self.demo_db_host,
            port=self.demo_db_port,
            database=self.demo_db_name,
        )
