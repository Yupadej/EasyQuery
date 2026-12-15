"""Write-access detection against a real Postgres (the seeded demo database)."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.db.crypto import SecretBox, load_key
from app.db.registry import ConnectionRegistry
from app.db.store import ConnectionStore
from app.models.onboarding import ConnectionInput
from app.services.onboarding import OnboardingError, OnboardingService
from seed.config import SeedSettings

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def seed_settings() -> SeedSettings:
    seed = SeedSettings()
    try:
        with create_engine(seed.admin_url()).connect() as conn:
            conn.execute(text("SELECT 1 FROM brands LIMIT 1"))
    except Exception:  # noqa: BLE001
        message = "Demo database not reachable or not seeded (run `task seed`)."
        if os.environ.get("EASYQUERY_REQUIRE_DB") == "1":
            pytest.fail(message)
        pytest.skip(message)
    return seed


@pytest.fixture
def service(tmp_path: Path) -> Iterator[OnboardingService]:
    settings = Settings(app_env="test", embedding_model="", data_dir=tmp_path)
    store = ConnectionStore.open(tmp_path, SecretBox(load_key("", tmp_path)))
    yield OnboardingService(settings, ConnectionRegistry(), store)
    store.dispose()


def _input(seed: SeedSettings, user: str, password: str) -> ConnectionInput:
    return ConnectionInput(
        name="pg",
        dialect="postgresql",
        host=seed.demo_db_host,
        port=seed.demo_db_port,
        database=seed.demo_db_name,
        username=user,
        password=SecretStr(password),
    )


def test_reader_is_read_only(service: OnboardingService, seed_settings: SeedSettings) -> None:
    data = _input(
        seed_settings,
        seed_settings.demo_db_reader_user,
        seed_settings.demo_db_reader_password.get_secret_value(),
    )
    result = service.test(service.build_url(data))
    assert (result.write_access, result.tables, result.warnings) == ("none", 8, [])


def test_owner_account_is_flagged(service: OnboardingService, seed_settings: SeedSettings) -> None:
    data = _input(
        seed_settings,
        seed_settings.demo_db_admin_user,
        seed_settings.demo_db_admin_password.get_secret_value(),
    )
    info = service.add("local", data)
    assert info.write_access == "possible"
    assert "can change data" in info.warnings[0]


def test_bad_password_message_has_no_secret(
    service: OnboardingService, seed_settings: SeedSettings
) -> None:
    data = _input(seed_settings, seed_settings.demo_db_reader_user, "Wr0ng-Secret-Value")
    with pytest.raises(OnboardingError) as caught:
        service.test(service.build_url(data))
    assert "Wr0ng-Secret-Value" not in caught.value.message
    assert "password authentication failed" in caught.value.message


def test_saved_postgres_sessions_are_read_only(
    service: OnboardingService, seed_settings: SeedSettings
) -> None:
    data = _input(
        seed_settings,
        seed_settings.demo_db_admin_user,
        seed_settings.demo_db_admin_password.get_secret_value(),
    )
    service.add("local", data)
    registry = service._registry
    with (
        registry.engine("pg").connect() as conn,
        pytest.raises(DBAPIError, match="read-only"),
    ):
        conn.execute(text("DELETE FROM reviews WHERE id = -1"))
