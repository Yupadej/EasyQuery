from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from app.services.executor import (
    NotReadOnlyError,
    QueryExecutionError,
    execute_read,
    to_json_value,
)


def test_reads_return_columns_and_rows(library_url: URL) -> None:
    engine = create_engine(library_url)
    result = execute_read(
        engine, "SELECT title, genre FROM books ORDER BY id LIMIT 500", row_limit=500
    )
    assert result.columns == ["title", "genre"]
    assert result.rows[0] == ["The Dispossessed", "Science Fiction"]
    assert result.row_count == 3
    assert result.truncated is False


def test_reaching_the_row_limit_sets_truncated(library_url: URL) -> None:
    engine = create_engine(library_url)
    result = execute_read(engine, "SELECT id FROM books LIMIT 2", row_limit=2)
    assert result.row_count == 2
    assert result.truncated is True


def test_percent_and_colon_literals_are_passed_through(library_url: URL) -> None:
    engine = create_engine(library_url)
    result = execute_read(
        engine, "SELECT title, 'a:1 %s' AS x FROM books WHERE title LIKE '%Earth%'", row_limit=5
    )
    assert result.rows == [["A Wizard of Earthsea", "a:1 %s"]]


@pytest.mark.parametrize(
    "sql", ["DELETE FROM books", "SELECT 1; DELETE FROM books", "UPDATE books SET genre = 'x'"]
)
def test_executor_refuses_anything_but_reads(library_url: URL, sql: str) -> None:
    engine = create_engine(library_url)
    with pytest.raises(NotReadOnlyError):
        execute_read(engine, sql, row_limit=5)
    assert execute_read(engine, "SELECT COUNT(*) FROM books", row_limit=5).rows == [[3]]


def test_database_errors_are_reported(library_url: URL) -> None:
    engine = create_engine(library_url)
    with pytest.raises(QueryExecutionError, match="no such column"):
        execute_read(engine, "SELECT nope FROM books", row_limit=5)


def test_sqlite_connections_are_query_only(library_url: URL) -> None:
    engine = create_engine(library_url)
    execute_read(engine, "SELECT 1", row_limit=1)  # installs the query_only hook
    with engine.connect() as conn, pytest.raises(Exception, match="readonly"):
        conn.exec_driver_sql("DELETE FROM books")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("12"), 12),
        (Decimal("12.50"), 12.5),
        (date(2025, 11, 28), "2025-11-28"),
        (datetime(2025, 11, 28, 9, 30), "2025-11-28T09:30:00"),
        (b"\x00\x01", "<2 bytes>"),
        ([Decimal("1.5"), None], [1.5, None]),
    ],
)
def test_to_json_value(value: object, expected: object) -> None:
    assert to_json_value(value) == expected
