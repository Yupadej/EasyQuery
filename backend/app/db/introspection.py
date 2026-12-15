"""Read a database's structure so the LLM knows what it can query.

Works with any SQLAlchemy database. For each table it collects columns, types, keys,
foreign keys and comments. For short text columns it also samples the distinct values
(for example every brand name), so a question that says "Calvin Klein" can be matched to
``brands.name`` exactly instead of the model guessing.
"""

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field

from sqlalchemy import String, Text, column, inspect, select, table
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.expression import ColumnClause
from sqlalchemy.types import TypeEngine

logger = logging.getLogger(__name__)

# Never sample values from columns that look personal or secret: sample values are sent to
# the LLM, which may be a cloud provider.
_SENSITIVE_NAME_PARTS = (
    "email", "phone", "mobile", "first_name", "last_name", "full_name", "middle_name",
    "customer_name", "contact_name", "person_name", "member_name", "employee_name",
    "user_name", "username", "address", "street", "zip", "postcode", "password", "passwd",
    "secret", "token", "ssn", "tax_id", "card", "iban", "birth", "salary",
)  # fmt: skip


def _looks_sensitive(column_name: str) -> bool:
    lowered = column_name.lower()
    return any(part in lowered for part in _SENSITIVE_NAME_PARTS)


@dataclass(frozen=True)
class ColumnInfo:
    """One column of a table."""

    name: str
    type: str
    nullable: bool
    primary_key: bool = False
    comment: str | None = None
    references: str | None = None
    """``table.column`` this column points at, if it is a foreign key."""
    sample_values: tuple[str, ...] = ()
    """Every distinct value, when the column is short text with few distinct values."""


@dataclass(frozen=True)
class TableInfo:
    """One table and its columns."""

    name: str
    columns: tuple[ColumnInfo, ...]
    comment: str | None = None

    def column_names(self) -> list[str]:
        """Return the column names in order."""
        return [c.name for c in self.columns]

    def foreign_keys(self) -> list[tuple[str, str, str]]:
        """Return ``(column, referenced_table, referenced_column)`` for each foreign key."""
        out = []
        for col in self.columns:
            if col.references:
                ref_table, ref_col = col.references.rsplit(".", 1)
                out.append((col.name, ref_table, ref_col))
        return out


@dataclass(frozen=True)
class SchemaInfo:
    """Everything Easy Query knows about one database's structure."""

    dialect: str
    tables: tuple[TableInfo, ...] = field(default_factory=tuple)

    def table(self, name: str) -> TableInfo:
        """Return a table by name.

        Raises:
            KeyError: If there is no such table.
        """
        for t in self.tables:
            if t.name == name:
                return t
        raise KeyError(name)

    def table_names(self) -> list[str]:
        """Return all table names in order."""
        return [t.name for t in self.tables]

    def fingerprint(self) -> str:
        """Hash of the structure and sample values. Changes when the schema changes."""
        payload = json.dumps(asdict(self), sort_keys=True, default=str).encode()
        return hashlib.sha256(payload).hexdigest()[:16]


def _is_text(col_type: TypeEngine[object]) -> bool:
    return isinstance(col_type, String | Text)


def _sample_values(
    engine: Engine, table_name: str, column_name: str, limit: int, schema: str | None
) -> tuple[str, ...]:
    """Return all distinct values if there are at most ``limit`` of them, else nothing."""
    col: ColumnClause[object] = column(column_name)
    query = (
        select(col)
        .select_from(table(table_name, col, schema=schema))
        .where(col.is_not(None))
        .distinct()
        .limit(limit + 1)
    )
    try:
        with engine.connect() as conn:
            values = [str(v) for v in conn.execute(query).scalars()]
    except SQLAlchemyError as exc:
        logger.warning("Could not sample %s.%s: %s", table_name, column_name, type(exc).__name__)
        return ()
    if len(values) > limit:
        return ()
    return tuple(sorted(values))


def introspect(
    engine: Engine,
    *,
    sample_values: bool = True,
    max_distinct_values: int = 50,
    schema: str | None = None,
) -> SchemaInfo:
    """Read tables, columns, keys and comments from a database.

    Args:
        engine: Engine to inspect. A read-only account is enough.
        sample_values: Collect distinct values of short text columns.
        max_distinct_values: Only columns with at most this many distinct values are sampled.
        schema: Database schema to read; the default schema when ``None``.

    Returns:
        The schema description, with tables sorted by name.
    """
    if engine.dialect.name == "duckdb":
        return _introspect_duckdb(
            engine, sample_values=sample_values, max_distinct_values=max_distinct_values
        )
    inspector = inspect(engine)
    tables: list[TableInfo] = []
    for table_name in sorted(inspector.get_table_names(schema=schema)):
        pk = set(
            inspector.get_pk_constraint(table_name, schema=schema).get("constrained_columns") or []
        )
        references: dict[str, str] = {}
        for fk in inspector.get_foreign_keys(table_name, schema=schema):
            for local, remote in zip(
                fk["constrained_columns"], fk["referred_columns"], strict=False
            ):
                references[local] = f"{fk['referred_table']}.{remote}"
        try:
            table_comment = inspector.get_table_comment(table_name, schema=schema).get("text")
        except NotImplementedError:
            table_comment = None

        columns = []
        for col in inspector.get_columns(table_name, schema=schema):
            name = col["name"]
            col_type = col["type"]
            samples: tuple[str, ...] = ()
            if (
                sample_values
                and _is_text(col_type)
                and name not in pk
                and not _looks_sensitive(name)
            ):
                samples = _sample_values(engine, table_name, name, max_distinct_values, schema)
            columns.append(
                ColumnInfo(
                    name=name,
                    type=str(col_type).lower(),
                    nullable=bool(col.get("nullable", True)),
                    primary_key=name in pk,
                    comment=col.get("comment"),
                    references=references.get(name),
                    sample_values=samples,
                )
            )
        tables.append(TableInfo(name=table_name, columns=tuple(columns), comment=table_comment))
    return SchemaInfo(dialect=engine.dialect.name, tables=tuple(tables))


def _introspect_duckdb(
    engine: Engine, *, sample_values: bool, max_distinct_values: int
) -> SchemaInfo:
    """Read a DuckDB database through its own catalog functions.

    SQLAlchemy's generic reflection does not work with DuckDB's Postgres-flavoured catalog,
    so this reads ``duckdb_tables()``, ``duckdb_columns()`` and ``duckdb_constraints()``.
    """
    scope = "schema_name = current_schema() AND NOT internal"
    with engine.connect() as conn:
        table_rows = conn.exec_driver_sql(
            f"SELECT table_name, comment FROM duckdb_tables() WHERE {scope} ORDER BY 1"  # noqa: S608
        ).fetchall()
        column_rows = conn.exec_driver_sql(
            "SELECT table_name, column_name, data_type, is_nullable, comment "  # noqa: S608
            f"FROM duckdb_columns() WHERE {scope} ORDER BY table_name, column_index"
        ).fetchall()
        constraint_rows = conn.exec_driver_sql(
            "SELECT table_name, constraint_type, constraint_column_names, referenced_table, "
            "referenced_column_names FROM duckdb_constraints() "
            "WHERE schema_name = current_schema()"
        ).fetchall()

    primary: dict[str, set[str]] = {}
    references: dict[tuple[str, str], str] = {}
    for table_name, kind, cols, ref_table, ref_cols in constraint_rows:
        if kind == "PRIMARY KEY":
            primary.setdefault(table_name, set()).update(cols or [])
        elif kind == "FOREIGN KEY" and ref_table:
            for local, remote in zip(cols or [], ref_cols or [], strict=False):
                references[(table_name, local)] = f"{ref_table}.{remote}"

    columns_by_table: dict[str, list[ColumnInfo]] = {}
    for table_name, name, data_type, nullable, comment in column_rows:
        is_pk = name in primary.get(table_name, set())
        samples: tuple[str, ...] = ()
        type_name = str(data_type).upper()
        if (
            sample_values
            and (type_name.startswith("VARCHAR") or type_name == "TEXT")
            and not is_pk
            and not _looks_sensitive(name)
        ):
            samples = _sample_values(engine, table_name, name, max_distinct_values, None)
        columns_by_table.setdefault(table_name, []).append(
            ColumnInfo(
                name=name,
                type=str(data_type).lower(),
                nullable=bool(nullable),
                primary_key=is_pk,
                comment=comment or None,
                references=references.get((table_name, name)),
                sample_values=samples,
            )
        )
    tables = tuple(
        TableInfo(name=name, columns=tuple(columns_by_table.get(name, [])), comment=comment or None)
        for name, comment in table_rows
    )
    return SchemaInfo(dialect="duckdb", tables=tables)
