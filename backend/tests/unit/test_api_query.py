"""HTTP layer for /api/query and /api/connections, on a SQLite connection."""

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy.engine import URL

from app.api.deps import get_llm
from tests.conftest import ScriptedLLM


def library_client(
    make_client: Callable[..., TestClient], library_url: URL, *replies: str
) -> TestClient:
    client = make_client()
    app = client.app
    app.state.registry.register("library", library_url, statement_timeout_seconds=5)  # type: ignore[attr-defined]
    llm = ScriptedLLM(*replies)
    app.dependency_overrides[get_llm] = lambda: llm  # type: ignore[attr-defined]
    return client


def test_query_endpoint(make_client: Callable[..., TestClient], library_url: URL) -> None:
    client = library_client(make_client, library_url, "SELECT name FROM authors ORDER BY name")
    response = client.post("/api/query", json={"question": "List authors", "connection": "library"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["rows"] == [["Chinua Achebe"], ["Ursula Le Guin"]]
    assert body["model"] == "scripted / test"
    assert body["debug"] is None


def test_unknown_connection_is_404(
    make_client: Callable[..., TestClient], library_url: URL
) -> None:
    client = library_client(make_client, library_url)
    response = client.post("/api/query", json={"question": "anything", "connection": "nope"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_question_is_validated(make_client: Callable[..., TestClient], library_url: URL) -> None:
    client = library_client(make_client, library_url)
    assert (
        client.post("/api/query", json={"question": "", "connection": "library"}).status_code == 422
    )


def test_connections_never_expose_credentials(
    make_client: Callable[..., TestClient], library_url: URL
) -> None:
    client = library_client(make_client, library_url)
    response = client.get("/api/connections")
    library = next(c for c in response.json() if c["name"] == "library")
    assert library["dialect"] == "sqlite"
    assert library["location"] == "library.db"
    names = {c["name"] for c in response.json()}
    assert {"demo", "uploads", "library"} <= names
    assert "change-me" not in response.text and "password" not in response.text


def test_schema_and_reindex(make_client: Callable[..., TestClient], library_url: URL) -> None:
    client = library_client(make_client, library_url)
    schema = client.get("/api/connections/library/schema").json()
    books = next(t for t in schema["tables"] if t["name"] == "books")
    genre = next(c for c in books["columns"] if c["name"] == "genre")
    assert genre["sample_values"] == ["Fantasy", "Literary Fiction", "Science Fiction"]
    loans = next(t for t in schema["tables"] if t["name"] == "loans")
    email = next(c for c in loans["columns"] if c["name"] == "member_email")
    assert email["sample_values"] == []  # personal columns are never sampled
    reindexed = client.post("/api/connections/library/reindex").json()
    assert reindexed == {
        "connection": "library",
        "tables": 3,
        "examples": 0,
        "retrieval_mode": "keyword",
    }
