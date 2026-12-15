import pytest
from sqlalchemy.engine import URL

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.db.registry import (
    DEMO_CONNECTION,
    ConnectionRegistry,
    build_registry,
    connect_args_for,
)


def test_build_registry_registers_demo(settings: Settings) -> None:
    registry = build_registry(settings)
    assert registry.names() == [DEMO_CONNECTION]
    assert registry.entry(DEMO_CONNECTION).dialect == "postgresql"


def test_unknown_connection_raises_not_found() -> None:
    with pytest.raises(NotFoundError):
        ConnectionRegistry().engine("nope")


def test_engine_is_created_lazily_and_reused() -> None:
    registry = ConnectionRegistry()
    registry.register("mem", URL.create("sqlite", database=":memory:"), statement_timeout_seconds=5)
    assert registry.entry("mem").engine is None
    first = registry.engine("mem")
    assert registry.engine("mem") is first
    registry.dispose_all()
    assert registry.entry("mem").engine is None


def test_postgres_sessions_are_read_only_with_timeout() -> None:
    args = connect_args_for("postgresql", 10)
    assert "default_transaction_read_only=on" in str(args["options"])
    assert "statement_timeout=10000" in str(args["options"])


def test_other_dialects_get_no_postgres_options() -> None:
    assert connect_args_for("sqlite", 10) == {}


def test_unregister_release_and_ownership() -> None:
    registry = ConnectionRegistry()
    url = URL.create("sqlite", database=":memory:")
    registry.register("shared", url, statement_timeout_seconds=5)
    registry.register("mine", url, statement_timeout_seconds=5, source="saved", owner="alice")
    assert registry.visible_names("alice") == ["shared", "mine"]
    assert registry.visible_names("bob") == ["shared"]
    with pytest.raises(NotFoundError):
        registry.entry_for("mine", "bob")
    engine = registry.engine("mine")
    registry.release("mine")
    assert registry.entry("mine").engine is None
    assert registry.engine("mine") is not engine  # reopened on demand
    registry.unregister("mine")
    registry.unregister("mine")  # unknown names are ignored
    assert registry.names() == ["shared"]
