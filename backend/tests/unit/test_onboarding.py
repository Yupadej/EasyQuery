"""Building, testing, saving and removing connections (SQLite and DuckDB files)."""

import sqlite3
from pathlib import Path

import duckdb
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.db.crypto import SecretBox, load_key
from app.db.introspection import introspect
from app.db.registry import ConnectionRegistry, build_registry, connect_args_for
from app.db.store import ConnectionStore
from app.models.onboarding import ConnectionInput
from app.services.onboarding import (
    UNREADABLE_WARNING,
    ConnectionExistsError,
    OnboardingError,
    OnboardingService,
    mysql_write_access,
)


@pytest.fixture
def files_dir(settings: Settings) -> Path:
    path = settings.data_dir / "files"
    path.mkdir(parents=True)
    con = sqlite3.connect(path / "shop.db")
    con.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)")
    con.execute("INSERT INTO items VALUES (1, 'hat')")
    con.commit()
    con.close()
    duck = duckdb.connect(str(path / "warehouse.duckdb"))
    duck.execute("CREATE TABLE stock (sku VARCHAR PRIMARY KEY, qty INTEGER)")
    duck.execute("CREATE TABLE moves (id INTEGER, sku VARCHAR REFERENCES stock(sku))")
    duck.execute("COMMENT ON TABLE stock IS 'Units on hand.'")
    duck.close()
    return path


@pytest.fixture
def service(settings: Settings) -> OnboardingService:
    registry = build_registry(settings)
    store = ConnectionStore.open(settings.data_dir, SecretBox(load_key("", settings.data_dir)))
    return OnboardingService(settings, registry, store)


def test_input_needs_url_or_fields() -> None:
    with pytest.raises(ValidationError, match="Provide either"):
        ConnectionInput(name="sales")
    with pytest.raises(ValidationError):
        ConnectionInput(name="Bad Name", url=SecretStr("sqlite://"))


@pytest.mark.parametrize(
    ("url", "driver"),
    [
        ("postgresql://u:p@h:5432/d", "postgresql+psycopg"),
        ("postgres://u:p@h/d", "postgresql+psycopg"),
        ("mysql://u:p@h/d", "mysql+pymysql"),
        ("mariadb://u:p@h/d", "mariadb+pymysql"),
        ("postgresql+psycopg2://u:p@h/d", "postgresql+psycopg2"),
    ],
)
def test_url_driver_normalisation(service: OnboardingService, url: str, driver: str) -> None:
    built = service.build_url(ConnectionInput(name="x1", url=SecretStr(url)))
    assert built.drivername == driver


def test_fields_build_a_url(service: OnboardingService) -> None:
    built = service.build_url(
        ConnectionInput(
            name="sales",
            dialect="postgresql",
            host="db",
            port=5432,
            database="sales",
            username="reader",
            password=SecretStr("p@ss"),
        )
    )
    assert built.drivername == "postgresql+psycopg"
    assert built.password == "p@ss"
    assert "p@ss" not in str(built)


def test_file_databases_must_be_inside_data_files(
    service: OnboardingService, files_dir: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.db"
    sqlite3.connect(outside).close()
    with pytest.raises(OnboardingError, match="data/files"):
        service.build_url(ConnectionInput(name="x1", dialect="sqlite", database=str(outside)))
    with pytest.raises(OnboardingError, match="data/files"):
        service.build_url(ConnectionInput(name="x1", dialect="sqlite", database="../outside.db"))
    with pytest.raises(OnboardingError, match="not found"):
        service.build_url(ConnectionInput(name="x1", dialect="sqlite", database="missing.db"))
    url = service.build_url(ConnectionInput(name="x1", dialect="sqlite", database="shop.db"))
    assert url.query == {"mode": "ro", "uri": "true"}


def test_test_reports_tables_and_read_only(service: OnboardingService, files_dir: Path) -> None:
    url = service.build_url(ConnectionInput(name="x1", dialect="sqlite", database="shop.db"))
    result = service.test(url)
    assert (result.ok, result.tables, result.write_access, result.warnings) == (True, 1, "none", [])


def test_missing_driver_is_explained(service: OnboardingService) -> None:
    url = service.build_url(ConnectionInput(name="x1", url=SecretStr("nosuchdb://u:p@h/d")))
    with pytest.raises(OnboardingError, match="No driver"):
        service.test(url)


def test_add_list_remove(service: OnboardingService, files_dir: Path) -> None:
    info = service.add("local", ConnectionInput(name="shop", dialect="sqlite", database="shop.db"))
    assert (info.name, info.source, info.location, info.write_access) == (
        "shop",
        "saved",
        "shop.db",
        "none",
    )
    names = [c.name for c in service.list_connections("local")]
    assert names == ["demo", "shop"]
    with pytest.raises(ConnectionExistsError):
        service.add("local", ConnectionInput(name="shop", dialect="sqlite", database="shop.db"))
    with pytest.raises(ConnectionExistsError):
        service.add("local", ConnectionInput(name="demo", dialect="sqlite", database="shop.db"))
    service.remove("local", "shop")
    assert [c.name for c in service.list_connections("local")] == ["demo"]
    with pytest.raises(NotFoundError):
        service.remove("local", "demo")


def test_connections_are_private_to_their_owner(
    service: OnboardingService, files_dir: Path
) -> None:
    service.add("alice", ConnectionInput(name="shop", dialect="sqlite", database="shop.db"))
    assert "shop" not in [c.name for c in service.list_connections("bob")]
    with pytest.raises(NotFoundError):
        service.remove("bob", "shop")


def test_saved_connections_reload_and_survive_key_changes(
    settings: Settings, files_dir: Path
) -> None:
    def make(key: str) -> OnboardingService:
        store = ConnectionStore.open(settings.data_dir, SecretBox(load_key(key, settings.data_dir)))
        return OnboardingService(settings, ConnectionRegistry(), store)

    make("").add("local", ConnectionInput(name="shop", dialect="sqlite", database="shop.db"))
    assert make("").load_saved() == 1

    other = make(Fernet.generate_key().decode())
    assert other.load_saved() == 0
    [info] = other.list_connections("local")
    assert info.warnings == [UNREADABLE_WARNING]
    other.remove("local", "shop")  # an unreadable connection can still be removed
    assert other.list_connections("local") == []


@pytest.mark.parametrize(
    ("grants", "expected"),
    [
        (["GRANT USAGE ON *.* TO `r`@`%`", "GRANT SELECT ON `shop`.* TO `r`@`%`"], "none"),
        (["GRANT SELECT, INSERT ON `shop`.* TO `w`@`%`"], "possible"),
        (["GRANT ALL PRIVILEGES ON *.* TO `root`@`localhost` WITH GRANT OPTION"], "possible"),
        (["GRANT SELECT ON `inserts_log`.* TO `r`@`%`"], "none"),  # names don't count
    ],
)
def test_mysql_grants(grants: list[str], expected: str) -> None:
    assert mysql_write_access(grants) == expected


def test_dialect_hardening_arguments() -> None:
    assert connect_args_for("mysql", 10)["init_command"] == "SET SESSION TRANSACTION READ ONLY"
    assert connect_args_for("duckdb", 10) == {"read_only": True}


def test_duckdb_introspection(service: OnboardingService, files_dir: Path) -> None:
    url = service.build_url(
        ConnectionInput(name="wh", dialect="duckdb", database="warehouse.duckdb")
    )
    from sqlalchemy import create_engine

    engine = create_engine(url, connect_args={"read_only": True})
    info = introspect(engine)
    assert info.dialect == "duckdb"
    assert info.table("stock").comment == "Units on hand."
    sku = info.table("stock").columns[0]
    assert sku.primary_key
    moves_sku = next(c for c in info.table("moves").columns if c.name == "sku")
    assert moves_sku.references == "stock.sku"
    engine.dispose()
