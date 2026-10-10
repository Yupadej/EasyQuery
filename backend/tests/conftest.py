from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every Easy Query setting from the environment.

    Docker Compose sets some of them (for example DEMO_DB_PORT=5432), which would
    otherwise leak into tests that check defaults.
    """
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture
def settings(clean_env: None) -> Settings:
    """Settings that ignore .env and the environment, so unit tests are reproducible."""
    return Settings(_env_file=None, app_env="test")  # type: ignore[call-arg]


def ollama_transport(models: list[str], status_code: int = 200) -> httpx.MockTransport:
    """Fake Ollama /api/tags endpoint."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(status_code, json={"models": [{"name": m} for m in models]})

    return httpx.MockTransport(handler)


@pytest.fixture
def make_client(settings: Settings) -> Iterator[Callable[..., TestClient]]:
    """Build a TestClient with an optional fake LLM transport."""
    clients: list[TestClient] = []

    def factory(
        app_settings: Settings | None = None, transport: httpx.MockTransport | None = None
    ) -> TestClient:
        app = create_app(app_settings or settings)
        client = TestClient(app)
        client.__enter__()  # run the lifespan
        if transport is not None:
            app.state.http_client = httpx.AsyncClient(transport=transport)
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.__exit__(None, None, None)
