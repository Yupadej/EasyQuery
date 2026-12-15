"""Schemas for adding connections and uploading files."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator

WriteAccess = Literal["none", "possible", "unknown"]
ConnectionSourceName = Literal["env", "saved", "uploads"]
SupportedDialect = Literal["postgresql", "mysql", "mariadb", "sqlite", "duckdb"]


class ConnectionInput(BaseModel):
    """How to reach a database: either a full ``url`` or the individual fields.

    The password (or a URL containing one) is encrypted before it is stored and is never
    returned by the API or written to logs.
    """

    name: str = Field(
        min_length=2,
        max_length=40,
        pattern=r"^[a-z][a-z0-9_-]*$",
        description="Short name, e.g. 'sales'. Lowercase letters, digits, - and _.",
        examples=["sales"],
    )
    description: str = Field(default="", max_length=500)
    url: SecretStr | None = Field(
        default=None,
        description="SQLAlchemy URL, e.g. postgresql://user:pass@host:5432/db (overrides fields).",
    )
    dialect: SupportedDialect | None = None
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str | None = Field(
        default=None, max_length=255, description="Database name, or file name for sqlite/duckdb."
    )
    username: str | None = Field(default=None, max_length=128)
    password: SecretStr | None = None

    @model_validator(mode="after")
    def _url_or_fields(self) -> "ConnectionInput":
        if self.url is None and (self.dialect is None or not self.database):
            msg = "Provide either 'url', or 'dialect' and 'database' (plus host and login)."
            raise ValueError(msg)
        return self


class ConnectionTestResult(BaseModel):
    """Outcome of trying a connection."""

    ok: bool
    dialect: str
    tables: int
    write_access: WriteAccess
    warnings: list[str] = Field(default_factory=list)


class ConnectionInfo(BaseModel):
    """A connection as shown to users. Never includes passwords or usernames."""

    name: str
    dialect: str
    source: ConnectionSourceName
    location: str = Field(description="Host/port/database or file name, without credentials.")
    description: str = ""
    write_access: WriteAccess
    created_at: datetime | None = None
    warnings: list[str] = Field(default_factory=list)


class UploadedColumn(BaseModel):
    """A column of an uploaded table."""

    name: str
    type: str


class UploadedTable(BaseModel):
    """A table created from an uploaded file."""

    table: str
    source_file: str | None = None
    rows: int
    columns: list[UploadedColumn]
    replaced: bool = False
