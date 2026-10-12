"""Decide in code, never with the LLM, whether generated SQL may run.

Rule 1 of the spec: SQL executes only when :func:`classify` returns ``READ``. The SQL is
parsed with sqlglot and the whole syntax tree is checked, so a write hidden inside a CTE
(``WITH d AS (DELETE ...) SELECT ...``) is still caught.

* ``READ``: exactly one ``SELECT`` (or ``UNION``/``INTERSECT``/``EXCEPT`` of selects)
  with no writes, no ``SELECT INTO``, no row locks and no dangerous functions.
* ``WRITE``: changes data or structure. Blocked now; Phase 6 routes it to an admin.
* ``UNSAFE``: unparseable, several statements, or something that is neither a plain read
  nor a reviewable write (``SET``, ``COPY``, ``pg_sleep()`` ...). Always rejected.
"""

from dataclasses import dataclass, field
from enum import StrEnum

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

# SQLAlchemy dialect name -> sqlglot dialect name.
_DIALECTS = {
    "postgresql": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "sqlite": "sqlite",
    "mssql": "tsql",
    "oracle": "oracle",
    "duckdb": "duckdb",
    "snowflake": "snowflake",
    "bigquery": "bigquery",
}

_WRITE_NODES: tuple[type[exp.Expr], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Grant,
    exp.Revoke,
    exp.Comment,
    exp.LoadData,
)

_UNSAFE_NODES: tuple[type[exp.Expr], ...] = (
    exp.Into,  # SELECT ... INTO new_table creates a table
    exp.Lock,  # SELECT ... FOR UPDATE takes row locks
    exp.Command,
    exp.Copy,
    exp.Set,
    exp.Use,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Pragma,
    exp.Kill,
    exp.Analyze,
    exp.Cache,
    exp.Uncache,
)

# Statements sqlglot keeps as raw commands that would change data or structure.
_WRITE_COMMANDS = frozenset(
    {
        "alter",
        "call",
        "cluster",
        "comment",
        "create",
        "do",
        "drop",
        "grant",
        "import",
        "refresh",
        "reindex",
        "revoke",
        "truncate",
        "vacuum",
    }
)

# Functions with side effects, server access or denial-of-service potential.
_BLOCKED_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_advisory_lock",
        "pg_advisory_xact_lock",
        "pg_try_advisory_lock",
        "lo_import",
        "lo_export",
        "lo_unlink",
        "dblink",
        "dblink_exec",
        "dblink_connect",
        "set_config",
        "nextval",
        "setval",
        "query_to_xml",
        "query_to_json",
        "sleep",
        "benchmark",
        "load_file",
        "xp_cmdshell",
        "load_extension",
        "readfile",
        "writefile",
    }
)


class StatementKind(StrEnum):
    """What a statement would do if executed."""

    READ = "read"
    WRITE = "write"
    UNSAFE = "unsafe"


@dataclass(frozen=True)
class Classification:
    """Result of :func:`classify`."""

    kind: StatementKind
    reason: str
    statement: exp.Expr | None = field(default=None, repr=False, compare=False)
    tables: tuple[str, ...] = ()

    @property
    def is_read(self) -> bool:
        """True only for a single, safe read."""
        return self.kind is StatementKind.READ


def sqlglot_dialect(sqlalchemy_dialect: str) -> str | None:
    """Map a SQLAlchemy dialect name to sqlglot's; ``None`` means generic SQL."""
    return _DIALECTS.get(sqlalchemy_dialect)


def _function_name(node: exp.Expr) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    if isinstance(node, exp.Func):
        return node.sql_name().lower()
    return ""


def _referenced_tables(statement: exp.Expr) -> tuple[str, ...]:
    cte_names = {cte.alias_or_name for cte in statement.find_all(exp.CTE)}
    names = {t.name for t in statement.find_all(exp.Table) if t.name and t.name not in cte_names}
    return tuple(sorted(names))


def classify(sql: str, dialect: str | None = None) -> Classification:
    """Classify one SQL string.

    Args:
        sql: SQL text, typically produced by the LLM.
        dialect: sqlglot dialect name (see :func:`sqlglot_dialect`).

    Returns:
        The classification. Only ``StatementKind.READ`` may be executed.
    """
    if not sql or not sql.strip():
        return Classification(StatementKind.UNSAFE, "Empty SQL.")
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except SqlglotError as exc:
        return Classification(StatementKind.UNSAFE, f"Could not parse SQL: {exc}".splitlines()[0])

    if len(statements) != 1:
        return Classification(
            StatementKind.UNSAFE, f"Expected exactly one statement, found {len(statements)}."
        )
    statement = statements[0]

    if isinstance(statement, exp.Command):
        keyword = str(statement.this).split()[0].lower() if statement.this else ""
        if keyword in _WRITE_COMMANDS:
            return Classification(StatementKind.WRITE, f"{keyword.upper()} changes the database.")
        return Classification(
            StatementKind.UNSAFE, f"{keyword.upper() or 'Command'} is not a query."
        )

    for node in statement.walk():
        if isinstance(node, _WRITE_NODES):
            return Classification(
                StatementKind.WRITE,
                f"{type(node).__name__.upper()} changes the database.",
                statement,
                _referenced_tables(statement),
            )
    for node in statement.walk():
        if isinstance(node, _UNSAFE_NODES):
            return Classification(StatementKind.UNSAFE, f"{type(node).__name__} is not allowed.")
        name = _function_name(node)
        if name in _BLOCKED_FUNCTIONS:
            return Classification(StatementKind.UNSAFE, f"Function {name}() is not allowed.")

    if not isinstance(statement, exp.Select | exp.SetOperation):
        return Classification(StatementKind.UNSAFE, f"{type(statement).__name__} is not a query.")

    return Classification(
        StatementKind.READ, "Single read-only query.", statement, _referenced_tables(statement)
    )


def enforce_limit(statement: exp.Expr, limit: int) -> exp.Expr:
    """Return a copy of a read query that returns at most ``limit`` rows.

    An existing smaller numeric ``LIMIT`` is kept. Set operations are wrapped in an outer
    ``SELECT * FROM (...) LIMIT n`` so the cap applies to the combined result.
    """
    if isinstance(statement, exp.Select):
        existing = statement.args.get("limit")
        current = existing.expression if isinstance(existing, exp.Limit) else None
        if isinstance(current, exp.Literal) and current.is_int and int(current.name) <= limit:
            return statement.copy()
        return statement.limit(limit, copy=True)
    if not isinstance(statement, exp.Query):
        msg = f"Cannot limit a {type(statement).__name__}"
        raise TypeError(msg)
    wrapped = exp.select("*").from_(statement.copy().subquery("easyquery_result"))
    return wrapped.limit(limit)


def render(statement: exp.Expr, dialect: str | None, *, pretty: bool = True) -> str:
    """Turn a parsed statement back into SQL text for display and execution."""
    return statement.sql(dialect=dialect, pretty=pretty)
