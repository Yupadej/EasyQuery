"""Turn uploaded files into tables you can ask questions about.

Spreadsheets and data files (CSV, TSV, Excel, Parquet, JSON) become tables in one DuckDB
database per user (``DATA_DIR/uploads/<user>/uploads.duckdb``), registered as the
``uploads`` connection. SQLite and DuckDB database files are kept as-is in
``DATA_DIR/files`` and added as connections of their own.

Writing happens only here, through a separate read-write DuckDB connection. Questions
always go through the registry's read-only connection.
"""

# All dynamic SQL in this module builds identifiers with _quote() and literals with
# _sql_string(), so the string-built queries are safe.
# ruff: noqa: S608

import csv
import logging
import re
import shutil
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb
from sqlalchemy.engine import URL

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.db.registry import UPLOADS_CONNECTION, ConnectionRegistry
from app.models.onboarding import ConnectionInput, UploadedColumn, UploadedTable
from app.services.onboarding import ConnectionExistsError, OnboardingService
from app.services.query import RetrievalService

logger = logging.getLogger(__name__)

TABULAR_EXTENSIONS = {
    ".csv": "csv",
    ".tsv": "csv",
    ".txt": "csv",
    ".xlsx": "excel",
    ".parquet": "parquet",
    ".json": "json",
    ".jsonl": "json",
    ".ndjson": "json",
}
DATABASE_EXTENSIONS: dict[str, Literal["sqlite", "duckdb"]] = {
    ".db": "sqlite",
    ".sqlite": "sqlite",
    ".sqlite3": "sqlite",
    ".duckdb": "duckdb",
}
ALLOWED_EXTENSIONS = sorted([*TABULAR_EXTENSIONS, *DATABASE_EXTENSIONS])

# Words a model is likely to leave unquoted; tables named like this get a suffix.
_RESERVED = frozenset(
    [
        "all",
        "and",
        "as",
        "by",
        "case",
        "cast",
        "check",
        "column",
        "create",
        "default",
        "delete",
        "desc",
        "distinct",
        "drop",
        "else",
        "end",
        "except",
        "from",
        "grant",
        "group",
        "having",
        "in",
        "index",
        "insert",
        "intersect",
        "into",
        "is",
        "join",
        "key",
        "limit",
        "not",
        "null",
        "offset",
        "on",
        "or",
        "order",
        "primary",
        "select",
        "set",
        "table",
        "then",
        "to",
        "union",
        "unique",
        "update",
        "user",
        "using",
        "values",
        "view",
        "when",
        "where",
        "with",
    ]
)


class UploadError(AppError):
    """The file could not be turned into a table."""

    status_code = 400
    code = "upload_failed"


class UploadConflictError(AppError):
    """A table with that name exists and ``replace`` was not set."""

    status_code = 409
    code = "table_exists"


class UploadTooLargeError(AppError):
    """The file is bigger than ``UPLOAD_MAX_MB``."""

    status_code = 413
    code = "file_too_large"


def table_name_from(filename: str) -> str:
    """Make a safe, unquoted-friendly table name from a file name."""
    stem = Path(filename).stem.lower()
    name = re.sub(r"[^a-z0-9]+", "_", stem).strip("_") or "uploaded"
    if name[0].isdigit():
        name = f"t_{name}"
    if name in _RESERVED:
        name = f"{name}_data"
    return name[:50]


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


class UploadService:
    """Loads files into a user's DuckDB database and keeps the registry in sync."""

    def __init__(
        self,
        settings: Settings,
        registry: ConnectionRegistry,
        retrieval: RetrievalService,
        onboarding: OnboardingService,
    ) -> None:
        """Wire the service. Nothing is touched on disk until a user is registered."""
        self._settings = settings
        self._registry = registry
        self._retrieval = retrieval
        self._onboarding = onboarding
        self._locks: dict[str, threading.Lock] = {}

    # ------------------------------------------------------------------ paths

    def _user_dir(self, user: str) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9_-]", "_", user) or "user"
        return self._settings.data_dir / "uploads" / safe

    def database_path(self, user: str) -> Path:
        """The user's DuckDB file."""
        return self._user_dir(user) / "uploads.duckdb"

    def temp_dir(self, user: str) -> Path:
        """Where incoming files are written before loading."""
        path = self._user_dir(user) / "incoming"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _lock(self, user: str) -> threading.Lock:
        return self._locks.setdefault(user, threading.Lock())

    # ------------------------------------------------------------------ registry

    def ensure_registered(self, user: str) -> None:
        """Create the user's (empty) DuckDB file if needed and register ``uploads``."""
        path = self.database_path(user)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            duckdb.connect(str(path)).close()
        self._registry.register(
            UPLOADS_CONNECTION,
            URL.create("duckdb", database=path.as_posix()),
            statement_timeout_seconds=self._settings.query_timeout_seconds,
            source="uploads",
            owner=user,
        )

    def _write_connection(self, user: str) -> duckdb.DuckDBPyConnection:
        # DuckDB allows one configuration per file per process, so close the read-only
        # pool before opening for writing. It reopens automatically on the next question.
        self._registry.release(UPLOADS_CONNECTION)
        try:
            return duckdb.connect(str(self.database_path(user)))
        except duckdb.Error as exc:
            msg = "Uploads are busy answering a question. Try again in a moment."
            raise UploadError(msg) from exc

    # ------------------------------------------------------------------ uploads

    def ingest(
        self,
        user: str,
        file_path: Path,
        original_name: str,
        *,
        table_name: str | None = None,
        replace: bool = False,
    ) -> UploadedTable:
        """Load one file into the user's uploads database (or register a database file).

        Args:
            user: Owner of the upload.
            file_path: The uploaded file on disk (it is consumed).
            original_name: File name as uploaded; its extension picks the reader.
            table_name: Optional table (or connection) name; derived from the file name
                when omitted.
            replace: Overwrite an existing table with the same name.

        Raises:
            UploadError: Unsupported type or unreadable file.
            UploadConflictError: The table exists and ``replace`` is false.
        """
        extension = Path(original_name).suffix.lower()
        if extension in DATABASE_EXTENSIONS:
            return self._add_database_file(user, file_path, original_name, table_name)
        kind = TABULAR_EXTENSIONS.get(extension)
        if kind is None:
            allowed = ", ".join(ALLOWED_EXTENSIONS)
            raise UploadError(f"Unsupported file type '{extension}'. Allowed: {allowed}.")
        name = table_name_from(table_name or original_name)

        with self._lock(user):
            conn = self._write_connection(user)
            try:
                exists = bool(
                    conn.execute(
                        "SELECT count(*) FROM duckdb_tables() "
                        "WHERE table_name = ? AND NOT internal",
                        [name],
                    ).fetchone()[0]  # type: ignore[index]
                )
                if exists and not replace:
                    msg = (
                        f"A table named '{name}' already exists. "
                        "Upload with replace=true or pick another name."
                    )
                    raise UploadConflictError(msg)
                source_sql = self._source_sql(conn, kind, file_path, user)
                conn.execute(f"CREATE OR REPLACE TABLE {_quote(name)} AS {source_sql}")
                counted = conn.execute(f"SELECT count(*) FROM {_quote(name)}").fetchone()
                rows = int(counted[0]) if counted else 0
                stamp = datetime.now(UTC).strftime("%Y-%m-%d")
                comment = f"Uploaded from {Path(original_name).name} on {stamp} ({rows} rows)."
                conn.execute(f"COMMENT ON TABLE {_quote(name)} IS {_sql_string(comment)}")
                columns = [
                    UploadedColumn(name=str(col), type=str(typ).lower())
                    for col, typ, *_ in conn.execute(f"DESCRIBE {_quote(name)}").fetchall()
                ]
                conn.execute("CHECKPOINT")
            except duckdb.Error as exc:
                message = str(exc).splitlines()[0][:300]
                raise UploadError(f"Could not read {Path(original_name).name}: {message}") from exc
            finally:
                conn.close()
                file_path.unlink(missing_ok=True)

        self._retrieval.forget(UPLOADS_CONNECTION)
        logger.info("Loaded %s rows into uploads table %r", rows, name)
        return UploadedTable(
            table=name,
            source_file=Path(original_name).name,
            rows=rows,
            columns=columns,
            replaced=exists,
        )

    def _source_sql(self, conn: duckdb.DuckDBPyConnection, kind: str, path: Path, user: str) -> str:
        literal = _sql_string(path.as_posix())
        if kind == "parquet":
            return f"SELECT * FROM read_parquet({literal})"
        if kind == "json":
            return f"SELECT * FROM read_json_auto({literal})"
        if kind == "excel":
            path = self._excel_to_csv(path, user)
            literal = _sql_string(path.as_posix())
        # CSV: try UTF-8 first, then Latin-1 (common for files saved by Excel on Windows).
        utf8 = f"SELECT * FROM read_csv_auto({literal}, normalize_names = true)"
        try:
            conn.execute(f"DESCRIBE {utf8}")
        except duckdb.InvalidInputException as exc:
            if "unicode" not in str(exc).lower():
                raise
            return (
                f"SELECT * FROM read_csv({literal}, normalize_names = true, encoding = 'latin-1')"
            )
        return utf8

    def _excel_to_csv(self, path: Path, user: str) -> Path:
        """Convert the first sheet of an .xlsx file to CSV (works offline, no extensions)."""
        from openpyxl import load_workbook

        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:
            raise UploadError(f"Could not open the Excel file: {type(exc).__name__}") from exc
        csv_path = self.temp_dir(user) / f"{path.stem}.csv"
        try:
            sheet = workbook.worksheets[0]
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                for row in sheet.iter_rows(values_only=True):
                    if any(cell is not None for cell in row):
                        writer.writerow(["" if cell is None else cell for cell in row])
        finally:
            workbook.close()
        path.unlink(missing_ok=True)
        return csv_path

    def _add_database_file(
        self, user: str, file_path: Path, original_name: str, name: str | None
    ) -> UploadedTable:
        """Keep a SQLite/DuckDB file in data/files and add it as its own connection."""
        extension = Path(original_name).suffix.lower()
        connection = table_name_from(name or original_name)
        files_dir = self._settings.data_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)
        target = files_dir / f"{connection}{extension}"
        if target.exists():
            file_path.unlink(missing_ok=True)
            raise ConnectionExistsError(f"A database file named '{target.name}' already exists.")
        shutil.move(str(file_path), target)
        try:
            info = self._onboarding.add(
                user,
                ConnectionInput(
                    name=connection,
                    dialect=DATABASE_EXTENSIONS[extension],
                    database=target.name,
                    description=f"Uploaded database file {Path(original_name).name}",
                ),
            )
        except AppError:
            target.unlink(missing_ok=True)
            raise
        return UploadedTable(
            table=info.name, source_file=Path(original_name).name, rows=0, columns=[]
        )

    # ------------------------------------------------------------------ listing

    def list_tables(self, user: str) -> list[UploadedTable]:
        """Tables in the user's uploads database (read through the read-only connection)."""
        if not self.database_path(user).exists():
            return []
        engine = self._registry.engine(UPLOADS_CONNECTION)
        result = []
        with engine.connect() as conn:
            rows = conn.exec_driver_sql(
                "SELECT table_name, comment, estimated_size FROM duckdb_tables() "
                "WHERE NOT internal ORDER BY table_name"
            ).fetchall()
            for table, comment, size in rows:
                described = conn.exec_driver_sql(f"DESCRIBE {_quote(table)}").fetchall()
                columns = [
                    UploadedColumn(name=str(c[0]), type=str(c[1]).lower()) for c in described
                ]
                source = None
                if comment and comment.startswith("Uploaded from "):
                    source = comment.removeprefix("Uploaded from ").split(" on ", 1)[0]
                result.append(
                    UploadedTable(
                        table=table, source_file=source, rows=int(size or 0), columns=columns
                    )
                )
        return result

    def delete_table(self, user: str, table: str) -> None:
        """Drop an uploaded table.

        Raises:
            NotFoundError: If there is no such table.
        """
        with self._lock(user):
            conn = self._write_connection(user)
            try:
                found = conn.execute(
                    "SELECT count(*) FROM duckdb_tables() WHERE table_name = ? AND NOT internal",
                    [table],
                ).fetchone()[0]  # type: ignore[index]
                if not found:
                    raise NotFoundError(f"No uploaded table named '{table}'.")
                conn.execute(f"DROP TABLE {_quote(table)}")
                conn.execute("CHECKPOINT")
            finally:
                conn.close()
        self._retrieval.forget(UPLOADS_CONNECTION)
