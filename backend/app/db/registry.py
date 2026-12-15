"""Registry of named database connections.

Easy Query works with any SQLAlchemy database, so nothing here knows about the demo
schema. Each entry is a lazily created engine, opened read-only wherever the database
supports it: Postgres and MySQL sessions start in read-only transactions, DuckDB files
open in read-only mode, and SQLite connections are ``query_only``. That is a second line
of defence behind the sqlglot check and the database account's own privileges.
"""

import logging
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine

from app.core.config import Settings
from app.core.errors import NotFoundError

logger = logging.getLogger(__name__)

DEMO_CONNECTION = "demo"
UPLOADS_CONNECTION = "uploads"
SYSTEM_OWNER = "system"

ConnectionSource = Literal["env", "saved", "uploads"]


@dataclass
class ConnectionEntry:
    """A registered connection and its lazily created engine."""

    name: str
    url: URL
    statement_timeout_seconds: int
    source: ConnectionSource = "env"
    owner: str = SYSTEM_OWNER
    engine: Engine | None = field(default=None, repr=False)

    @property
    def dialect(self) -> str:
        """Return the backend name, for example ``postgresql`` or ``sqlite``."""
        return self.url.get_backend_name()


class ConnectionRegistry:
    """Holds named connections and hands out engines on demand."""

    def __init__(self) -> None:
        """Create an empty registry."""
        self._entries: dict[str, ConnectionEntry] = {}

    def register(
        self,
        name: str,
        url: URL,
        *,
        statement_timeout_seconds: int,
        source: ConnectionSource = "env",
        owner: str = SYSTEM_OWNER,
    ) -> None:
        """Add or replace a connection.

        Args:
            name: Unique connection name.
            url: SQLAlchemy URL. Its password is never logged.
            statement_timeout_seconds: Server-side timeout applied where supported.
            source: Where the connection came from (``.env``, saved, or uploads).
            owner: User who owns it; ``system`` connections are visible to everyone.
        """
        if name in self._entries:
            self._dispose_entry(self._entries[name])
        self._entries[name] = ConnectionEntry(name, url, statement_timeout_seconds, source, owner)
        logger.info("Registered connection %r (%s)", name, url.render_as_string(hide_password=True))

    def unregister(self, name: str) -> None:
        """Remove a connection and close its pool. Unknown names are ignored."""
        entry = self._entries.pop(name, None)
        if entry is not None:
            self._dispose_entry(entry)
            logger.info("Removed connection %r", name)

    def release(self, name: str) -> None:
        """Close a connection's pool but keep it registered (it reopens on next use)."""
        if name in self._entries:
            self._dispose_entry(self._entries[name])

    def names(self) -> list[str]:
        """Return the registered connection names in insertion order."""
        return list(self._entries)

    def visible_names(self, user: str) -> list[str]:
        """Names of connections a user may query: shared ones plus their own."""
        return [n for n, e in self._entries.items() if e.owner in (SYSTEM_OWNER, user)]

    def entry_for(self, name: str, user: str) -> ConnectionEntry:
        """Return a connection the user may access.

        Raises:
            NotFoundError: If it does not exist or belongs to someone else.
        """
        entry = self.entry(name)
        if entry.owner not in (SYSTEM_OWNER, user):
            raise NotFoundError(f"Unknown database connection: {name}")
        return entry

    def entry(self, name: str) -> ConnectionEntry:
        """Return a connection entry.

        Raises:
            NotFoundError: If no connection has that name.
        """
        try:
            return self._entries[name]
        except KeyError:
            raise NotFoundError(f"Unknown database connection: {name}") from None

    def engine(self, name: str) -> Engine:
        """Return the engine for a connection, creating it on first use."""
        entry = self.entry(name)
        if entry.engine is None:
            entry.engine = _build_engine(entry)
        return entry.engine

    def dispose_all(self) -> None:
        """Close every pooled connection. Called on app shutdown."""
        for entry in self._entries.values():
            self._dispose_entry(entry)

    @staticmethod
    def _dispose_entry(entry: ConnectionEntry) -> None:
        if entry.engine is not None:
            entry.engine.dispose()
            entry.engine = None


def connect_args_for(dialect: str, statement_timeout_seconds: int) -> dict[str, object]:
    """Return driver connect arguments that harden a connection for reads.

    * Postgres: ``statement_timeout`` and ``default_transaction_read_only=on``.
    * MySQL / MariaDB (PyMySQL): every session starts with
      ``SET SESSION TRANSACTION READ ONLY``, plus a client-side read timeout.
    * DuckDB: the database file is opened read-only.
    * SQLite: made ``query_only`` by the executor.

    Args:
        dialect: SQLAlchemy backend name, e.g. ``postgresql``.
        statement_timeout_seconds: Timeout to apply.

    Returns:
        Keyword arguments for the DBAPI ``connect`` call.
    """
    if dialect == "postgresql":
        timeout_ms = statement_timeout_seconds * 1000
        return {
            "options": f"-c statement_timeout={timeout_ms} -c default_transaction_read_only=on",
            "connect_timeout": 5,
        }
    if dialect in ("mysql", "mariadb"):
        return {
            "init_command": "SET SESSION TRANSACTION READ ONLY",
            "connect_timeout": 5,
            "read_timeout": statement_timeout_seconds + 5,
        }
    if dialect == "duckdb":
        return {"read_only": True}
    return {}


def _build_engine(entry: ConnectionEntry) -> Engine:
    connect_args = connect_args_for(entry.dialect, entry.statement_timeout_seconds)
    return create_engine(entry.url, pool_pre_ping=True, connect_args=connect_args)


def build_registry(settings: Settings) -> ConnectionRegistry:
    """Create the registry with the connections configured in settings.

    Only the demo database comes from settings. Saved connections and uploads are added
    by the onboarding services at startup.
    """
    registry = ConnectionRegistry()
    registry.register(
        DEMO_CONNECTION,
        settings.demo_db_reader_url(),
        statement_timeout_seconds=settings.query_timeout_seconds,
    )
    return registry
