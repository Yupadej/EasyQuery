"""Dependency checks behind ``/api/health/ready``.

These checks let anyone confirm a fresh install works: the read-only database account
can connect, and the configured LLM is reachable with its model downloaded.
"""

import time

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.models.health import ComponentStatus


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def _check_database_sync(name: str, engine: Engine) -> ComponentStatus:
    start = time.perf_counter()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
        return ComponentStatus(
            name=f"database:{name}",
            status="error",
            detail=f"{type(exc).__name__}: could not connect. Is the database running and seeded?",
            latency_ms=_elapsed_ms(start),
        )
    return ComponentStatus(name=f"database:{name}", status="ok", latency_ms=_elapsed_ms(start))


async def check_database(name: str, engine: Engine) -> ComponentStatus:
    """Run ``SELECT 1`` on a connection without blocking the event loop.

    Args:
        name: Connection name, used in the result.
        engine: Engine to test.

    Returns:
        ``ok`` when the query succeeds, otherwise ``error`` with a short reason.
        The reason never includes the connection URL.
    """
    return await run_in_threadpool(_check_database_sync, name, engine)


def _check_hosted_llm(settings: Settings) -> ComponentStatus:
    """Hosted providers: check configuration only, without spending an API call."""
    if settings.llm_provider == "anthropic":
        configured = bool(settings.anthropic_api_key.get_secret_value())
        label, missing = f"anthropic / {settings.anthropic_model}", "ANTHROPIC_API_KEY"
    else:
        configured = bool(settings.openai_compat_model)
        label, missing = f"openai_compat / {settings.openai_compat_model}", "OPENAI_COMPAT_MODEL"
    if configured:
        return ComponentStatus(name="llm", status="ok", detail=f"{label} (configured)")
    return ComponentStatus(name="llm", status="error", detail=f"{missing} is not set.")


async def check_llm(settings: Settings, client: httpx.AsyncClient) -> ComponentStatus:
    """Check that the configured LLM provider is reachable and has its model.

    For Ollama this calls ``GET /api/tags`` and looks for ``OLLAMA_MODEL``. Hosted
    providers are only checked for configuration, so the health check costs nothing.

    Args:
        settings: App settings.
        client: HTTP client to use (injected so tests can mock it).

    Returns:
        The component status.
    """
    start = time.perf_counter()
    if settings.llm_provider != "ollama":
        return _check_hosted_llm(settings)
    base_url = settings.ollama_base_url.rstrip("/")
    try:
        response = await client.get(f"{base_url}/api/tags", timeout=5.0)
        response.raise_for_status()
        models = {m.get("name", "") for m in response.json().get("models", [])}
    except (httpx.HTTPError, ValueError) as exc:
        return ComponentStatus(
            name="llm",
            status="error",
            detail=f"Ollama not reachable at {base_url} ({type(exc).__name__}). Is Ollama running?",
            latency_ms=_elapsed_ms(start),
        )

    wanted = settings.ollama_model
    # Ollama reports "name:tag"; a bare name means ":latest".
    if wanted in models or f"{wanted}:latest" in models:
        return ComponentStatus(
            name="llm",
            status="ok",
            detail=f"ollama / {wanted}",
            latency_ms=_elapsed_ms(start),
        )
    return ComponentStatus(
        name="llm",
        status="error",
        detail=f"Model {wanted!r} not found in Ollama. Run: ollama pull {wanted}",
        latency_ms=_elapsed_ms(start),
    )
