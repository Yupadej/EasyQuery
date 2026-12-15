"""Add, test and remove database connections.

A new connection is tested before it is saved: Easy Query connects, counts the tables
and checks whether the account could change data. Accounts that can write are accepted
with a warning, because every query is still checked by sqlglot and run in a read-only
session, but a read-only account is strongly recommended.
"""

import logging
import re
from pathlib import Path
from typing import cast

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Connection, Engine, make_url
from sqlalchemy.exc import ArgumentError, NoSuchModuleError, SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.core.logging import redact
from app.db.introspection import introspect
from app.db.registry import (
    DEMO_CONNECTION,
    SYSTEM_OWNER,
    UPLOADS_CONNECTION,
    ConnectionRegistry,
    connect_args_for,
)
from app.db.store import ConnectionStore, SavedConnection
from app.models.onboarding import ConnectionInfo, ConnectionInput, ConnectionTestResult, WriteAccess

logger = logging.getLogger(__name__)

RESERVED_NAMES = frozenset({DEMO_CONNECTION, UPLOADS_CONNECTION})

_DRIVERS = {
    "postgresql": "postgresql+psycopg",
    "postgres": "postgresql+psycopg",
    "mysql": "mysql+pymysql",
    "mariadb": "mariadb+pymysql",
    "sqlite": "sqlite",
    "duckdb": "duckdb",
}
_FILE_DIALECTS = frozenset({"sqlite", "duckdb"})
_MYSQL_WRITE_GRANT = re.compile(
    r"\b(ALL PRIVILEGES|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|TRUNCATE)\b", re.IGNORECASE
)

WRITE_WARNING = (
    "This account can change data. Easy Query never runs writes (every query is checked and "
    "sessions are read-only), but a read-only database account is strongly recommended."
)
UNKNOWN_WARNING = (
    "Easy Query could not check whether this account is read-only. Every query is still "
    "checked before it runs, but a read-only database account is recommended."
)


UNREADABLE_WARNING = (
    "This connection was saved with a different SECRET_KEY and cannot be used. "
    "Remove it and add it again."
)


class OnboardingError(AppError):
    """A connection could not be added or tested."""

    status_code = 400
    code = "connection_failed"


class ConnectionExistsError(AppError):
    """The name is already taken."""

    status_code = 409
    code = "connection_exists"


def _sanitize(exc: BaseException) -> str:
    original = getattr(exc, "orig", None) or exc
    message = str(original).strip().splitlines()[0] if str(original).strip() else type(exc).__name__
    return redact(message)[:300]


def _location(url: URL) -> str:
    if url.get_backend_name() in _FILE_DIALECTS:
        return Path(str(url.database or "")).name or "(memory)"
    port = f":{url.port}" if url.port else ""
    return f"{url.host or 'localhost'}{port}/{url.database or ''}"


class OnboardingService:
    """Manages user-added connections: build, test, save, register and remove."""

    def __init__(
        self, settings: Settings, registry: ConnectionRegistry, store: ConnectionStore
    ) -> None:
        """Wire the service; call :meth:`load_saved` once at startup."""
        self._settings = settings
        self._registry = registry
        self._store = store

    # ------------------------------------------------------------------ building

    def build_url(self, data: ConnectionInput) -> URL:
        """Turn user input into a SQLAlchemy URL with a known driver.

        File databases (sqlite, duckdb) must live inside ``DATA_DIR``, so a connection can
        never point at arbitrary files on the server.

        Raises:
            OnboardingError: If the input cannot form a valid URL.
        """
        if data.url is not None:
            try:
                url = make_url(data.url.get_secret_value())
            except ArgumentError as exc:
                raise OnboardingError("That is not a valid connection URL.") from exc
            backend = url.get_backend_name()
            if url.drivername in _DRIVERS:
                url = url.set(drivername=_DRIVERS[url.drivername])
        else:
            assert data.dialect is not None  # noqa: S101 - guaranteed by the model validator
            backend = data.dialect
            url = URL.create(
                drivername=_DRIVERS[backend],
                username=data.username or None,
                password=data.password.get_secret_value() if data.password else None,
                host=None if backend in _FILE_DIALECTS else (data.host or "localhost"),
                port=None if backend in _FILE_DIALECTS else data.port,
                database=data.database,
            )
        if backend in _FILE_DIALECTS:
            url = self._file_url(url, backend)
        return url

    def _file_url(self, url: URL, backend: str) -> URL:
        allowed = (self._settings.data_dir / "files").resolve()
        raw = str(url.database or "").removeprefix("file:")
        candidate = Path(raw)
        path = (candidate if candidate.is_absolute() else allowed / candidate).resolve()
        if not path.is_relative_to(allowed):
            msg = f"File databases must be inside the data/files folder (got {candidate.name})."
            raise OnboardingError(msg)
        if not path.is_file():
            raise OnboardingError(f"File not found in data/files: {candidate.name}")
        if backend == "sqlite":
            # Read-only at the file level, on top of query_only.
            return URL.create(
                "sqlite", database=f"file:{path.as_posix()}", query={"mode": "ro", "uri": "true"}
            )
        return URL.create("duckdb", database=path.as_posix())

    # ------------------------------------------------------------------ testing

    def test(self, url: URL) -> ConnectionTestResult:
        """Connect, count tables and check write access. Nothing is saved.

        Raises:
            OnboardingError: With a credential-free message if the connection fails.
        """
        backend = url.get_backend_name()
        try:
            engine = create_engine(
                url,
                connect_args=connect_args_for(backend, self._settings.query_timeout_seconds),
                pool_pre_ping=True,
            )
        except NoSuchModuleError as exc:
            msg = f"No driver installed for '{url.drivername}'. See docs: Connecting your data."
            raise OnboardingError(msg) from exc
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                write_access = self._write_access(conn, backend)
            tables = self._count_tables(engine)
        except SQLAlchemyError as exc:
            raise OnboardingError(f"Could not connect: {_sanitize(exc)}") from exc
        except ModuleNotFoundError as exc:
            msg = f"No driver installed for '{url.drivername}' ({exc.name})."
            raise OnboardingError(msg) from exc
        finally:
            engine.dispose()

        warnings = []
        if write_access == "possible":
            warnings.append(WRITE_WARNING)
        elif write_access == "unknown":
            warnings.append(UNKNOWN_WARNING)
        if tables == 0:
            warnings.append("No tables were found for this account.")
        return ConnectionTestResult(
            ok=True, dialect=backend, tables=tables, write_access=write_access, warnings=warnings
        )

    @staticmethod
    def _count_tables(engine: Engine) -> int:
        if engine.dialect.name == "duckdb":
            return len(introspect(engine, sample_values=False).tables)
        return len(inspect(engine).get_table_names())

    @staticmethod
    def _write_access(conn: Connection, backend: str) -> WriteAccess:
        """Best-effort check of whether the account could change data."""
        try:
            if backend == "postgresql":
                return OnboardingService._postgres_write_access(conn)
            if backend in ("mysql", "mariadb"):
                grants = [str(row[0]) for row in conn.execute(text("SHOW GRANTS"))]
                return mysql_write_access(grants)
        except SQLAlchemyError as exc:
            logger.info("Write-access check failed (%s); treating as unknown.", type(exc).__name__)
            return "unknown"
        if backend in _FILE_DIALECTS:
            return "none"  # opened read-only at the file level
        return "unknown"

    @staticmethod
    def _postgres_write_access(conn: Connection) -> WriteAccess:
        superuser = conn.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar()
        if superuser:
            return "possible"
        can_write = conn.execute(
            text(
                """
                SELECT EXISTS (
                  SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE c.relkind IN ('r', 'p')
                    AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                    AND n.nspname NOT LIKE 'pg_toast%'
                    AND has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
                ) OR EXISTS (
                  SELECT 1 FROM pg_namespace n
                  WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
                    AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%'
                    AND has_schema_privilege(n.oid, 'CREATE')
                )
                """
            )
        ).scalar()
        return "possible" if can_write else "none"

    # ------------------------------------------------------------------ lifecycle

    def load_saved(self) -> int:
        """Register every saved connection. Returns how many were loaded."""
        loaded, unreadable = 0, []
        for item in self._store.list():
            if item.url is None:
                unreadable.append(item.name)
                continue
            self._register(item)
            loaded += 1
        if unreadable:
            logger.error(
                "Could not decrypt saved connections %s: SECRET_KEY (or data/secret.key) "
                "changed since they were saved. Remove and add them again.",
                ", ".join(sorted(unreadable)),
            )
        return loaded

    def _register(self, item: SavedConnection) -> None:
        if item.url is None:
            return
        self._registry.register(
            item.name,
            make_url(item.url),
            statement_timeout_seconds=self._settings.query_timeout_seconds,
            source="saved",
            owner=item.owner,
        )

    def add(self, user: str, data: ConnectionInput) -> ConnectionInfo:
        """Test and save a new connection, then make it available for questions.

        Raises:
            ConnectionExistsError: If the name is reserved or already used.
            OnboardingError: If the connection does not work.
        """
        if (
            data.name in RESERVED_NAMES
            or data.name in self._registry.names()
            or self._store.exists(user, data.name)
        ):
            raise ConnectionExistsError(f"A connection named '{data.name}' already exists.")
        url = self.build_url(data)
        result = self.test(url)
        saved = self._store.add(
            owner=user,
            name=data.name,
            dialect=result.dialect,
            display=_location(url),
            url=url.render_as_string(hide_password=False),
            description=data.description,
            write_access=result.write_access,
        )
        self._register(saved)
        logger.info("Added connection %r (%s)", data.name, result.dialect)
        return self._info(saved, warnings=result.warnings)

    def remove(self, user: str, name: str) -> None:
        """Delete a saved connection.

        Raises:
            NotFoundError: If the user has no saved connection with that name.
        """
        if name in self._registry.names():
            entry = self._registry.entry_for(name, user)
            if entry.source != "saved":
                raise NotFoundError(f"'{name}' is not a saved connection you can remove.")
        if not self._store.remove(user, name):
            raise NotFoundError(f"'{name}' is not a saved connection you can remove.")
        self._registry.unregister(name)

    def retest(self, user: str, name: str) -> ConnectionTestResult:
        """Test a registered connection again."""
        return self.test(self._registry.entry_for(name, user).url)

    def list_connections(self, user: str) -> list[ConnectionInfo]:
        """Every connection the user can query, without credentials."""
        saved = {s.name: s for s in self._store.list(user)}
        infos = [
            self._info(item, warnings=[UNREADABLE_WARNING])
            for item in saved.values()
            if item.url is None
        ]
        for name in self._registry.visible_names(user):
            entry = self._registry.entry(name)
            if name in saved:
                infos.append(self._info(saved[name]))
                continue
            infos.append(
                ConnectionInfo(
                    name=name,
                    dialect=entry.dialect,
                    source=entry.source,
                    location=_location(entry.url),
                    description="Demo clothing store" if name == DEMO_CONNECTION else "",
                    write_access="none"
                    if entry.owner == SYSTEM_OWNER or entry.source == "uploads"
                    else "unknown",
                )
            )
        return infos

    @staticmethod
    def _info(item: SavedConnection, warnings: list[str] | None = None) -> ConnectionInfo:
        return ConnectionInfo(
            name=item.name,
            dialect=item.dialect,
            source="saved",
            location=item.display,
            description=item.description,
            write_access=cast(WriteAccess, item.write_access),
            created_at=item.created_at,
            warnings=warnings or [],
        )


def mysql_write_access(grants: list[str]) -> WriteAccess:
    """Read ``SHOW GRANTS`` output and decide whether the account can change data.

    ``USAGE`` alone or ``SELECT`` grants mean read-only; any data or schema change
    privilege (or ``ALL PRIVILEGES``) means writes are possible.
    """
    for grant in grants:
        privileges = grant.split(" ON ", 1)[0]
        if _MYSQL_WRITE_GRANT.search(privileges):
            return "possible"
    return "none"
