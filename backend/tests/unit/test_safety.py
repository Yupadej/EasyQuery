"""Rule 1: only a single, safe read is ever classified READ."""

import pytest

from app.services.safety import (
    StatementKind,
    classify,
    enforce_limit,
    render,
    sqlglot_dialect,
)

PG = "postgres"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "select name from brands where tier = 'luxury'",
        "WITH t AS (SELECT 1 AS a) SELECT a FROM t",
        "SELECT 1 UNION ALL SELECT 2",
        "SELECT b.name, COUNT(*) FROM brands b JOIN products p ON p.brand_id = b.id GROUP BY 1",
        "SELECT * FROM orders WHERE order_date::date = DATE '2025-11-28'",
        "SELECT name FROM t WHERE name LIKE '%shirt%'",
    ],
)
def test_reads_are_allowed(sql: str) -> None:
    verdict = classify(sql, PG)
    assert verdict.kind is StatementKind.READ, verdict.reason
    assert verdict.is_read


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM brands",
        "UPDATE orders SET status = 'x'",
        "INSERT INTO brands (name) VALUES ('x')",
        "DROP TABLE brands",
        "CREATE TABLE x (a int)",
        "ALTER TABLE brands ADD COLUMN x int",
        "TRUNCATE brands",
        "GRANT SELECT ON brands TO public",
        "WITH gone AS (DELETE FROM brands RETURNING *) SELECT * FROM gone",
        "VACUUM",
    ],
)
def test_writes_are_classified_write(sql: str) -> None:
    assert classify(sql, PG).kind is StatementKind.WRITE


@pytest.mark.parametrize(
    ("sql", "reason_part"),
    [
        ("", "Empty"),
        ("   ", "Empty"),
        ("SELECT 1; SELECT 2", "exactly one"),
        ("SELECT 1; DROP TABLE brands", "exactly one"),
        ("SELECT * INTO copy FROM brands", "Into"),
        ("SELECT * FROM brands FOR UPDATE", "Lock"),
        ("SELECT pg_sleep(60)", "pg_sleep"),
        ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
        ("SELECT set_config('statement_timeout', '0', false)", "set_config"),
        ("SELECT nextval('orders_id_seq')", "nextval"),
        ("SET statement_timeout = 0", "Set"),
        ("COPY brands TO '/tmp/x'", ""),
        ("EXPLAIN SELECT 1", "EXPLAIN"),
        ("this is not sql at all", ""),
    ],
)
def test_unsafe_sql_is_rejected(sql: str, reason_part: str) -> None:
    verdict = classify(sql, PG)
    assert verdict.kind is not StatementKind.READ
    assert reason_part in verdict.reason


def test_referenced_tables_exclude_ctes() -> None:
    verdict = classify("WITH x AS (SELECT * FROM brands) SELECT * FROM x JOIN products ON 1=1", PG)
    assert verdict.tables == ("brands", "products")


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT * FROM brands", "LIMIT 500"),
        ("SELECT * FROM brands LIMIT 10", "LIMIT 10"),
        ("SELECT * FROM brands LIMIT 100000", "LIMIT 500"),
        ("SELECT 1 UNION SELECT 2", "AS easyquery_result LIMIT 500"),
    ],
)
def test_enforce_limit(sql: str, expected: str) -> None:
    verdict = classify(sql, PG)
    assert verdict.statement is not None
    limited = render(enforce_limit(verdict.statement, 500), PG, pretty=False)
    assert limited.endswith(expected)


def test_enforce_limit_does_not_mutate_input() -> None:
    verdict = classify("SELECT * FROM brands", PG)
    assert verdict.statement is not None
    enforce_limit(verdict.statement, 5)
    assert "LIMIT" not in render(verdict.statement, PG, pretty=False)


def test_dialect_mapping() -> None:
    assert sqlglot_dialect("postgresql") == "postgres"
    assert sqlglot_dialect("mssql") == "tsql"
    assert sqlglot_dialect("somethingnew") is None
