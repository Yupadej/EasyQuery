"""Run a read query and return JSON-friendly results.

Defence in depth: the executor re-checks the SQL with :func:`safety.classify` and
refuses anything that is not a READ, even though the caller already checked. Every query
runs in a transaction that is rolled back afterwards, on a connection that is read-only
at the session level (Postgres) or ``query_only`` (SQLite).
"""

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.errors import AppError
from app.services.safety import StatementKind, classify, sqlglot_dialect


class NotReadOnlyError(AppError):
    """Raised if anything other than a READ reaches the executor."""

    status_code = 403
    code = "not_read_only"


class QueryExecutionError(Exception):
    """The database rejected the query. ``message`` is safe to show and to send to the LLM."""

    def __init__(self, message: str) -> None:
        """Store the database's message."""
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class ResultSet:
    """Rows returned by a query."""

    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    elapsed_ms: float


def to_json_value(value: Any) -> Any:
    """Convert database values to JSON-safe ones (numbers stay numbers)."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return (
            int(value)
            if value == value.to_integral_value() and abs(value) < 2**53
            else float(value)
        )
    if isinstance(value, datetime | date | dt_time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(bytes(value))} bytes>"
    if isinstance(value, list | tuple):
        return [to_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json_value(v) for k, v in value.items()}
    return str(value)


def _database_message(exc: DBAPIError) -> str:
    original = exc.orig
    diag = getattr(original, "diag", None)
    primary = getattr(diag, "message_primary", None)
    if primary:
        hint = getattr(diag, "message_hint", None)
        return f"{primary}{f' HINT: {hint}' if hint else ''}"
    return str(original).splitlines()[0] if original else type(exc).__name__


def _enable_sqlite_query_only(engine: Engine) -> None:
    if engine.dialect.name != "sqlite" or getattr(engine, "_easyquery_query_only", False):
        return

    @event.listens_for(engine, "connect")
    def _query_only(dbapi_connection: Any, _: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA query_only = ON")
        cursor.close()

    engine._easyquery_query_only = True  # type: ignore[attr-defined]
    engine.dispose()


def execute_read(engine: Engine, sql: str, *, row_limit: int) -> ResultSet:
    """Execute a single read query.

    Args:
        engine: Engine for the target connection (ideally a read-only account).
        sql: SQL that already passed ``classify`` and ``enforce_limit``.
        row_limit: Rows to return at most; reaching it sets ``truncated`` (there may be
            more rows than were returned).

    Raises:
        NotReadOnlyError: If the SQL is not classified READ.
        QueryExecutionError: If the database rejects the query.
    """
    verdict = classify(sql, sqlglot_dialect(engine.dialect.name))
    if verdict.kind is not StatementKind.READ:
        raise NotReadOnlyError(f"Refusing to execute: {verdict.reason}")
    _enable_sqlite_query_only(engine)

    started = time.perf_counter()
    try:
        with engine.connect() as conn:
            try:
                # Raw driver call: no bind-parameter parsing, so "%" and ":x" in literals
                # reach the database untouched.
                result = conn.exec_driver_sql(sql, execution_options={"no_parameters": True})
                columns = list(result.keys())
                raw_rows = result.fetchmany(row_limit + 1)
            finally:
                conn.rollback()
    except DBAPIError as exc:
        raise QueryExecutionError(_database_message(exc)) from exc
    except SQLAlchemyError as exc:
        raise QueryExecutionError(type(exc).__name__) from exc

    # The SQL already carries LIMIT row_limit, so reaching it means there may be more rows.
    truncated = len(raw_rows) >= row_limit
    rows = [[to_json_value(v) for v in row] for row in raw_rows[:row_limit]]
    return ResultSet(
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
