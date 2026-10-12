from datetime import date

import pytest

from app.db.introspection import ColumnInfo, TableInfo
from app.services.examples import Example
from app.services.nl2sql import build_prompt, build_repair_prompt, extract_sql, render_table
from app.services.retrieval import RetrievedContext, ValueHint

AUTHORS = TableInfo(
    name="authors",
    comment="People who wrote books.",
    columns=(
        ColumnInfo("id", "integer", nullable=False, primary_key=True),
        ColumnInfo(
            "name",
            "varchar(80)",
            nullable=False,
            comment="Full name.",
            sample_values=("Chinua Achebe", "O'Brien", "Ursula Le Guin"),
        ),
    ),
)
BOOKS = TableInfo(
    name="books",
    columns=(
        ColumnInfo("id", "integer", nullable=False, primary_key=True),
        ColumnInfo("author_id", "integer", nullable=False, references="authors.id"),
    ),
)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("SELECT 1", "SELECT 1"),
        ("SELECT 1;", "SELECT 1"),
        ("```sql\nSELECT 1;\n```", "SELECT 1"),
        ("```\nSELECT 1\n```\nThis returns one.", "SELECT 1"),
        ("SQL: SELECT 1", "SELECT 1"),
        ("Here is the query:\nSELECT a\nFROM t\n\nThis query selects a.", "SELECT a\nFROM t"),
        ("WITH x AS (SELECT 1) SELECT * FROM x", "WITH x AS (SELECT 1) SELECT * FROM x"),
        ("Sure! DELETE FROM t", "DELETE FROM t"),
        ("SELECT 1; DROP TABLE t;", "SELECT 1; DROP TABLE t"),
    ],
)
def test_extract_sql(reply: str, expected: str) -> None:
    assert extract_sql(reply) == expected


def test_render_table_is_annotated_ddl() -> None:
    hint = ValueHint("authors", "name", "Ursula Le Guin", "le guin")
    ddl = render_table(AUTHORS, [hint])
    assert ddl.startswith("CREATE TABLE authors ( -- People who wrote books.")
    assert "id integer PRIMARY KEY," in ddl
    # The hinted value is listed first, and quotes are escaped.
    assert "Values: 'Ursula Le Guin', 'Chinua Achebe', 'O''Brien'" in ddl
    assert ddl.endswith(");")


def test_render_table_marks_foreign_keys() -> None:
    assert "author_id integer NOT NULL REFERENCES authors(id)" in render_table(BOOKS, [])


def test_build_prompt_contains_everything() -> None:
    context = RetrievedContext(
        tables=[AUTHORS, BOOKS],
        value_hints=[ValueHint("authors", "name", "Ursula Le Guin", "ursula le guin")],
        join_hints=["books.author_id = authors.id"],
        examples=[Example("How many authors?", "SELECT COUNT(*) FROM authors")],
    )
    prompt = build_prompt(
        "Books by Ursula Le Guin", context, dialect="postgresql", today=date(2026, 1, 2)
    )
    assert "PostgreSQL" in prompt.system
    assert "Today's date: 2026-01-02" in prompt.user
    assert "CREATE TABLE books" in prompt.user
    assert "- books.author_id = authors.id" in prompt.user
    assert "\"ursula le guin\" -> authors.name = 'Ursula Le Guin'" in prompt.user
    assert "Question: How many authors?\nSQL:\nSELECT COUNT(*) FROM authors" in prompt.user
    assert prompt.user.endswith("Question: Books by Ursula Le Guin\nSQL:")


def test_repair_prompt_includes_failed_sql_and_error() -> None:
    context = RetrievedContext(tables=[AUTHORS])
    original = build_prompt("q", context, dialect="sqlite")
    repaired = build_repair_prompt(
        original, "SELECT nam FROM authors", 'column "nam" does not exist'
    )
    assert repaired.system == original.system
    assert repaired.user.startswith(original.user)
    assert "SELECT nam FROM authors" in repaired.user
    assert 'column "nam" does not exist' in repaired.user
