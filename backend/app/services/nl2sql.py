"""Prompt building and SQL extraction for natural language to SQL.

The prompt is laid out the way code models are trained on: ``CREATE TABLE`` statements
with comments, then the question, then ``SQL:``. Retrieval keeps it short (only relevant
tables), and value hints tell the model the exact literals to use.
"""

import re
from dataclasses import dataclass
from datetime import date

from app.db.introspection import ColumnInfo, TableInfo
from app.services.retrieval import RetrievedContext, ValueHint

MAX_VALUES_IN_PROMPT = 12

_DIALECT_NAMES = {
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mariadb": "MariaDB",
    "sqlite": "SQLite",
    "mssql": "SQL Server (T-SQL)",
    "oracle": "Oracle",
    "duckdb": "DuckDB",
}

SYSTEM_PROMPT = """You translate questions about a database into one {dialect} query.

Rules:
- Reply with the SQL query only. No explanation, no markdown.
- Write exactly one SELECT statement (WITH ... SELECT is fine). Never modify data.
- Use only the tables and columns in the schema. Read the column comments.
- When "Matching values" are listed, use those exact values in your filters.
- Join tables with the listed join conditions and qualify columns with table aliases.
- Give computed columns short, readable aliases.
- If the question cannot be answered from this schema, reply with:
  SELECT 'Cannot answer: <short reason>' AS message"""


@dataclass(frozen=True)
class Prompt:
    """System prompt and user message sent to the LLM."""

    system: str
    user: str


def dialect_name(sqlalchemy_dialect: str) -> str:
    """Human-readable dialect name for the prompt."""
    return _DIALECT_NAMES.get(sqlalchemy_dialect, sqlalchemy_dialect)


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _column_line(col: ColumnInfo, hinted: set[str]) -> str:
    parts = [f"  {col.name} {col.type}"]
    if col.primary_key:
        parts.append("PRIMARY KEY")
    elif not col.nullable:
        parts.append("NOT NULL")
    if col.references:
        ref_table, ref_col = col.references.rsplit(".", 1)
        parts.append(f"REFERENCES {ref_table}({ref_col})")
    line = " ".join(parts)
    notes = []
    if col.comment:
        notes.append(col.comment.strip())
    if col.sample_values:
        values = [v for v in col.sample_values if v in hinted]
        values += [v for v in col.sample_values if v not in hinted]
        shown = values[:MAX_VALUES_IN_PROMPT]
        more = len(col.sample_values) - len(shown)
        listing = ", ".join(_quote(v) for v in shown) + (f" (+{more} more)" if more > 0 else "")
        notes.append(f"Values: {listing}")
    return f"{line}, -- {' '.join(notes)}" if notes else f"{line},"


def render_table(table: TableInfo, hints: list[ValueHint]) -> str:
    """Render one table as an annotated ``CREATE TABLE`` statement."""
    hinted = {h.value for h in hints if h.table == table.name}
    header = f"CREATE TABLE {table.name} (" + (
        f" -- {table.comment.strip()}" if table.comment else ""
    )
    lines = [_column_line(col, hinted) for col in table.columns]
    if lines:
        last = lines[-1]
        lines[-1] = (
            last.replace(",", "", 1) if last.endswith(",") else last.replace(", --", " --", 1)
        )
    return "\n".join([header, *lines, ");"])


def build_prompt(
    question: str,
    context: RetrievedContext,
    *,
    dialect: str,
    today: date | None = None,
) -> Prompt:
    """Assemble the prompt for one question.

    Args:
        question: The user's question.
        context: Output of retrieval.
        dialect: SQLAlchemy dialect name of the target database.
        today: Date used to resolve "last month" and similar. Defaults to today.
    """
    today = today or date.today()
    sections = [
        f"Database: {dialect_name(dialect)}",
        f"Today's date: {today.isoformat()}",
        "",
        "Schema:",
        "\n\n".join(render_table(t, context.value_hints) for t in context.tables),
    ]
    if context.join_hints:
        sections += ["", "Join conditions:", *(f"- {j}" for j in context.join_hints)]
    if context.value_hints:
        sections += ["", "Matching values (use exactly):"]
        sections += [
            f'- "{h.matched_text}" -> {h.table}.{h.column} = {_quote(h.value)}'
            for h in context.value_hints
        ]
    for example in context.examples:
        sections += ["", f"Question: {example.question}", "SQL:", example.sql.strip()]
    sections += ["", f"Question: {question.strip()}", "SQL:"]
    return Prompt(
        system=SYSTEM_PROMPT.format(dialect=dialect_name(dialect)), user="\n".join(sections)
    )


def build_repair_prompt(original: Prompt, failed_sql: str, error: str) -> Prompt:
    """Ask the model to fix a query the database rejected."""
    user = (
        f"{original.user}\n{failed_sql.strip()}\n\n"
        f"That query failed with this database error:\n{error.strip()}\n\n"
        "Write a corrected query for the same question.\nSQL:"
    )
    return Prompt(system=original.system, user=user)


_FENCE = re.compile(r"```(?:[a-zA-Z]+)?\s*\n?(.*?)```", re.DOTALL)
_SQL_START = re.compile(
    r"\b(WITH|SELECT|INSERT|UPDATE|DELETE|MERGE|CREATE|DROP|ALTER|TRUNCATE)\b", re.IGNORECASE
)
_PROSE_LINE = re.compile(r"^(This|The|Note|Explanation|Here|Above|It|In this|I |Assuming|Please)\b")


def extract_sql(text: str) -> str:
    """Pull the SQL out of a model reply.

    Handles markdown fences, a leading ``SQL:`` label, prose before the query and an
    explanation after it. Statements are not split here: if the model wrote several,
    the safety check sees all of them and rejects the reply.
    """
    text = text.strip()
    fenced = _FENCE.search(text)
    if fenced:
        text = fenced.group(1).strip()
    start = _SQL_START.search(text)
    if start:
        text = text[start.start() :]
    kept: list[str] = []
    for line in text.splitlines():
        if kept and _PROSE_LINE.match(line.strip()):
            break
        kept.append(line)
    sql = "\n".join(kept).strip()
    while sql.endswith(";"):
        sql = sql[:-1].rstrip()
    return sql
