"""Registry of named database connections.

Easy Query works with any SQLAlchemy database, so nothing here knows about the demo
schema. Each entry is a lazily created engine. Postgres connections get a
server-side statement timeout and read-only transactions as a second line of defence
behind the read-only role.
"""

import logging
from dataclasses import dataclass, field

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine

from app.core.config import Settings
from app.core.errors import NotFoundError

logger = logging.getLogger(__name__)

DEMO_CONNECTION = "demo"


@dataclass
class ConnectionEntry:
    """A registered connection and its lazily created engine."""

    name: str
    url: URL
    statement_timeout_seconds: int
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

    def register(self, name: str, url: URL, *, statement_timeout_seconds: int) -> None:
        """Add or replace a connection.

        Args:
            name: Unique connection name.
            url: SQLAlchemy URL. Its password is never logged.
            statement_timeout_seconds: Server-side timeout applied where supported.
        """
        if name in self._entries:
            self._dispose_entry(self._entries[name])
        self._entries[name] = ConnectionEntry(name, url, statement_timeout_seconds)
        logger.info("Registered connection %r (%s)", name, url.render_as_string(hide_password=True))

    def names(self) -> list[str]:
        """Return the registered connection names in insertion order."""
        return list(self._entries)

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

    For Postgres every session gets ``statement_timeout`` and
    ``default_transaction_read_only=on``. Other dialects get nothing extra here; their
    guards live in the executor (Phase 2).

    Args:
        dialect: SQLAlchemy backend name, e.g. ``postgresql``.
        statement_timeout_seconds: Timeout to apply.

    Returns:
        Keyword arguments for the DBAPI ``connect`` call.
    """
    if dialect != "postgresql":
        return {}
    timeout_ms = statement_timeout_seconds * 1000
    return {
        "options": f"-c statement_timeout={timeout_ms} -c default_transaction_read_only=on",
        "connect_timeout": 5,
    }


def _build_engine(entry: ConnectionEntry) -> Engine:
    connect_args = connect_args_for(entry.dialect, entry.statement_timeout_seconds)
    return create_engine(entry.url, pool_pre_ping=True, connect_args=connect_args)


def build_registry(settings: Settings) -> ConnectionRegistry:
    """Create the registry with the connections configured in settings.

    Phase 1 registers only the demo database. Phase 3 adds user-onboarded connections.
    """
    registry = ConnectionRegistry()
    registry.register(
        DEMO_CONNECTION,
        settings.demo_db_reader_url(),
        statement_timeout_seconds=settings.query_timeout_seconds,
    )
    return registry
