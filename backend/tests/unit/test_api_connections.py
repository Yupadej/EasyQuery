"""HTTP layer for adding, testing and removing connections."""

import sqlite3
from collections.abc import Callable

from fastapi.testclient import TestClient

from app.core.config import Settings


def _client_with_shop(make_client: Callable[..., TestClient], settings: Settings) -> TestClient:
    files = settings.data_dir / "files"
    files.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(files / "shop.db")
    con.execute("CREATE TABLE items (id INTEGER, label TEXT)")
    con.commit()
    con.close()
    return make_client()


def test_add_list_test_remove(make_client: Callable[..., TestClient], settings: Settings) -> None:
    client = _client_with_shop(make_client, settings)
    body = {"name": "shop", "dialect": "sqlite", "database": "shop.db"}

    tested = client.post("/api/connections/test", json=body)
    assert tested.json() == {
        "ok": True,
        "dialect": "sqlite",
        "tables": 1,
        "write_access": "none",
        "warnings": [],
    }

    created = client.post("/api/connections", json=body)
    assert created.status_code == 201
    assert created.json()["source"] == "saved"
    assert client.post("/api/connections", json=body).status_code == 409

    listed = {c["name"]: c for c in client.get("/api/connections").json()}
    assert set(listed) == {"demo", "uploads", "shop"}
    assert client.post("/api/connections/shop/test").json()["ok"] is True
    assert client.get("/api/connections/shop/schema").json()["tables"][0]["name"] == "items"

    assert client.delete("/api/connections/shop").status_code == 204
    assert client.delete("/api/connections/shop").status_code == 404
    assert client.delete("/api/connections/demo").status_code == 404


def test_secrets_never_come_back(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    body = {
        "name": "remote",
        "url": "postgresql://reader:Sup3r-Secret@127.0.0.1:1/db",
    }
    response = client.post("/api/connections", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "connection_failed"
    assert "Sup3r-Secret" not in response.text
    assert "Sup3r-Secret" not in client.get("/api/connections").text


def test_validation_errors(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    assert client.post("/api/connections", json={"name": "x"}).status_code == 422
    assert (
        client.post("/api/connections", json={"name": "Has Space", "url": "sqlite://"}).status_code
        == 422
    )


def test_readiness_ignores_user_connections(
    make_client: Callable[..., TestClient], settings: Settings
) -> None:
    client = _client_with_shop(make_client, settings)
    client.post(
        "/api/connections", json={"name": "shop", "dialect": "sqlite", "database": "shop.db"}
    )
    names = [c["name"] for c in client.get("/api/health/ready").json()["components"]]
    assert names == ["database:demo", "llm"]
