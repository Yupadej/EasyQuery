"""Credential encryption (rule 3) and the saved-connection store."""

import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from app.db.crypto import CredentialError, SecretBox, generate_key, load_key
from app.db.store import STORE_FILE_NAME, ConnectionStore

URL_WITH_PASSWORD = "postgresql+psycopg://reader:s3cr3t-pa55@db.example.com:5432/sales"


def test_round_trip() -> None:
    box = SecretBox(generate_key().encode())
    token = box.encrypt("hello")
    assert token != "hello"
    assert box.decrypt(token) == "hello"


def test_wrong_key_cannot_decrypt() -> None:
    token = SecretBox(generate_key().encode()).encrypt("hello")
    with pytest.raises(CredentialError, match="changed"):
        SecretBox(generate_key().encode()).decrypt(token)


def test_invalid_key_is_rejected() -> None:
    with pytest.raises(CredentialError, match="not a valid key"):
        SecretBox(b"too-short")


def test_configured_key_wins(tmp_path: Path) -> None:
    key = Fernet.generate_key().decode()
    assert load_key(key, tmp_path) == key.encode()
    assert not (tmp_path / "secret.key").exists()


def test_key_file_is_created_once_and_reused(tmp_path: Path) -> None:
    first = load_key("", tmp_path)
    second = load_key("", tmp_path)
    assert first == second
    key_file = tmp_path / "secret.key"
    assert key_file.is_file()
    if sys.platform != "win32":
        assert (key_file.stat().st_mode & 0o777) == 0o600


@pytest.fixture
def store(tmp_path: Path) -> ConnectionStore:
    return ConnectionStore.open(tmp_path, SecretBox(load_key("", tmp_path)))


def _add(store: ConnectionStore, name: str = "sales", owner: str = "local") -> None:
    store.add(
        owner=owner,
        name=name,
        dialect="postgresql",
        display="db.example.com:5432/sales",
        url=URL_WITH_PASSWORD,
        description="",
        write_access="none",
    )


def test_store_crud(store: ConnectionStore) -> None:
    _add(store)
    _add(store, name="other", owner="someone-else")
    assert [c.name for c in store.list("local")] == ["sales"]
    assert {c.name for c in store.list()} == {"sales", "other"}
    assert store.list("local")[0].url == URL_WITH_PASSWORD
    assert store.exists("local", "sales")
    assert store.remove("local", "sales")
    assert not store.remove("local", "sales")
    assert not store.exists("local", "sales")


def test_passwords_are_encrypted_at_rest(store: ConnectionStore, tmp_path: Path) -> None:
    _add(store)
    store.dispose()
    raw = (tmp_path / STORE_FILE_NAME).read_bytes()
    assert b"s3cr3t-pa55" not in raw
    assert b"reader" not in raw  # the whole URL is encrypted, username included


def test_rows_from_another_key_are_listed_without_url(tmp_path: Path) -> None:
    ConnectionStore.open(tmp_path, SecretBox(generate_key().encode())).add(
        owner="local",
        name="sales",
        dialect="postgresql",
        display="x",
        url=URL_WITH_PASSWORD,
        description="",
        write_access="none",
    )
    other = ConnectionStore.open(tmp_path, SecretBox(generate_key().encode()))
    [item] = other.list("local")
    assert item.url is None
    assert other.remove("local", "sales")
