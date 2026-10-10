from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.core.config import Settings
from app.services.health import check_llm
from tests.conftest import ollama_transport


def test_liveness(make_client: Callable[..., TestClient]) -> None:
    response = make_client().get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "test"}


def test_readiness_reports_unreachable_database(
    make_client: Callable[..., TestClient], settings: Settings
) -> None:
    unreachable = settings.model_copy(update={"demo_db_port": 1})
    client = make_client(unreachable, transport=ollama_transport(["qwen2.5-coder:3b"]))
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    components = {c["name"]: c for c in body["components"]}
    assert components["database:demo"]["status"] == "error"
    assert components["llm"]["status"] == "ok"
    # The connection URL and password must never reach the client.
    assert "change-me" not in response.text
    assert "postgresql" not in response.text


@pytest.mark.anyio
async def test_check_llm_ok(settings: Settings) -> None:
    async with httpx.AsyncClient(transport=ollama_transport(["qwen2.5-coder:3b"])) as client:
        status = await check_llm(settings, client)
    assert status.status == "ok"


@pytest.mark.anyio
async def test_check_llm_missing_model_suggests_pull(settings: Settings) -> None:
    async with httpx.AsyncClient(transport=ollama_transport(["llama3:latest"])) as client:
        status = await check_llm(settings, client)
    assert status.status == "error"
    assert "ollama pull qwen2.5-coder:3b" in (status.detail or "")


@pytest.mark.anyio
async def test_check_llm_accepts_implicit_latest_tag(settings: Settings) -> None:
    custom = settings.model_copy(update={"ollama_model": "sqlcoder"})
    async with httpx.AsyncClient(transport=ollama_transport(["sqlcoder:latest"])) as client:
        status = await check_llm(custom, client)
    assert status.status == "ok"


@pytest.mark.anyio
async def test_check_llm_unreachable(settings: Settings) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
        status = await check_llm(settings, client)
    assert status.status == "error"
    assert "Is Ollama running?" in (status.detail or "")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
