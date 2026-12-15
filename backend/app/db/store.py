"""Persistent storage for user-added connections.

A small SQLite database (``DATA_DIR/easyquery.db``) holds one row per connection. The
connection URL, which may contain a password, is stored only in encrypted form. Each row
has an owner so that per-user connections work once logins exist; until then every row
belongs to the single local user.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    insert,
    select,
)
from sqlalchemy.engine import Engine

from app.db.crypto import CredentialError, SecretBox

STORE_FILE_NAME = "easyquery.db"

_metadata = MetaData()

connections_table = Table(
    "connections",
    _metadata,
    Column("id", Integer, primary_key=True),
    Column("owner", String(64), nullable=False),
    Column("name", String(64), nullable=False),
    Column("dialect", String(32), nullable=False),
    Column("display", String(300), nullable=False),
    Column("url_encrypted", Text, nullable=False),
    Column("description", String(500), nullable=False, default=""),
    Column("write_access", String(16), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("owner", "name", name="uq_connections_owner_name"),
)


@dataclass(frozen=True)
class SavedConnection:
    """A stored connection. ``url`` is decrypted and must never leave the backend.

    ``url`` is None when the row cannot be decrypted (the key changed); such rows are
    listed so they can be removed, but never registered.
    """

    owner: str
    name: str
    dialect: str
    display: str
    url: str | None
    description: str
    write_access: str
    created_at: datetime


class ConnectionStore:
    """CRUD for saved connections, with encryption handled here and nowhere else."""

    def __init__(self, engine: Engine, box: SecretBox) -> None:
        """Wrap an engine for the metadata database and create tables if needed."""
        self._engine = engine
        self._box = box
        _metadata.create_all(engine)

    @classmethod
    def open(cls, data_dir: Path, box: SecretBox) -> "ConnectionStore":
        """Open (or create) the store in ``data_dir``."""
        data_dir.mkdir(parents=True, exist_ok=True)
        engine = create_engine(f"sqlite:///{(data_dir / STORE_FILE_NAME).as_posix()}")
        return cls(engine, box)

    def add(
        self,
        *,
        owner: str,
        name: str,
        dialect: str,
        display: str,
        url: str,
        description: str,
        write_access: str,
    ) -> SavedConnection:
        """Save a connection. The URL is encrypted before it is written."""
        created = datetime.now(UTC)
        with self._engine.begin() as conn:
            conn.execute(
                insert(connections_table).values(
                    owner=owner,
                    name=name,
                    dialect=dialect,
                    display=display,
                    url_encrypted=self._box.encrypt(url),
                    description=description,
                    write_access=write_access,
                    created_at=created,
                )
            )
        return SavedConnection(
            owner, name, dialect, display, url, description, write_access, created
        )

    def list(self, owner: str | None = None) -> list[SavedConnection]:
        """Return saved connections (all owners when ``owner`` is None), decrypted."""
        query = select(connections_table).order_by(connections_table.c.name)
        if owner is not None:
            query = query.where(connections_table.c.owner == owner)
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [
            SavedConnection(
                owner=row["owner"],
                name=row["name"],
                dialect=row["dialect"],
                display=row["display"],
                url=self._decrypt_or_none(row["url_encrypted"]),
                description=row["description"],
                write_access=row["write_access"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def _decrypt_or_none(self, token: str) -> str | None:
        try:
            return self._box.decrypt(token)
        except CredentialError:
            return None

    def exists(self, owner: str, name: str) -> bool:
        """True if the owner already has a connection with this name."""
        query = select(connections_table.c.id).where(
            connections_table.c.owner == owner, connections_table.c.name == name
        )
        with self._engine.connect() as conn:
            return conn.execute(query).first() is not None

    def remove(self, owner: str, name: str) -> bool:
        """Delete a connection. Returns False if it did not exist."""
        with self._engine.begin() as conn:
            result = conn.execute(
                delete(connections_table).where(
                    connections_table.c.owner == owner, connections_table.c.name == name
                )
            )
        return bool(result.rowcount)

    def dispose(self) -> None:
        """Close the store's connections."""
        self._engine.dispose()
