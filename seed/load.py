"""Load a generated dataset into Postgres and set up the read-only role."""

import time

from psycopg import sql
from sqlalchemy import Connection, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from seed.generate import Dataset
from seed.schema import LOAD_ORDER, metadata

CHUNK_SIZE = 5000


def wait_for_database(engine: Engine, timeout_seconds: float = 60) -> None:
    """Block until the database accepts connections.

    Useful right after ``docker compose up``, when Postgres is still starting.

    Raises:
        OperationalError: If the database is still unreachable after the timeout.
    """
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)
        else:
            return


def load_dataset(engine: Engine, dataset: Dataset) -> None:
    """Drop and recreate every demo table, then insert the dataset in one transaction.

    Args:
        engine: Engine connected as the database owner.
        dataset: Output of ``seed.generate.generate``.
    """
    with engine.begin() as conn:
        metadata.drop_all(conn)
        metadata.create_all(conn)
        for table in LOAD_ORDER:
            rows = dataset[table.name]
            for start in range(0, len(rows), CHUNK_SIZE):
                conn.execute(table.insert(), rows[start : start + CHUNK_SIZE])
            _reset_id_sequence(conn, table.name)
        conn.exec_driver_sql("ANALYZE")


def _reset_id_sequence(conn: Connection, table_name: str) -> None:
    # Rows were inserted with explicit ids; move the serial sequence past them.
    # table_name comes from our own metadata, never from user input.
    conn.execute(
        text(
            f"SELECT setval(pg_get_serial_sequence(:table, 'id'), "  # noqa: S608
            f"COALESCE((SELECT MAX(id) FROM {table_name}), 0) + 1, false)"
        ),
        {"table": table_name},
    )


def configure_reader_role(
    engine: Engine,
    *,
    role: str,
    password: str,
    database: str,
    statement_timeout_seconds: int,
) -> None:
    """Create or update the read-only login that Easy Query uses to run generated SQL.

    The role can connect and ``SELECT`` from the demo tables, nothing else. Every
    session it opens is read-only and has a statement timeout, even if the app forgets
    to set them.

    Args:
        engine: Engine connected as the database owner (needs CREATEROLE).
        role: Login name for the reader.
        password: Its password. Passed to Postgres as a literal, never logged.
        database: Database to grant access to.
        statement_timeout_seconds: Server-side timeout for every statement.
    """
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
        ).scalar()
        verb = sql.SQL("ALTER" if exists else "CREATE")
        role_id = sql.Identifier(role)
        db_id = sql.Identifier(database)
        statements = [
            sql.SQL(
                "{} ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION "
                "PASSWORD {}"
            ).format(verb, role_id, sql.Literal(password)),
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role_id),
            sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                role_id, sql.Literal(f"{statement_timeout_seconds}s")
            ),
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"),
            sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(db_id),
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db_id, role_id),
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role_id),
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(role_id),
        ]
        driver_conn = conn.connection.driver_connection
        assert driver_conn is not None  # noqa: S101 - narrowing for the type checker
        with driver_conn.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
