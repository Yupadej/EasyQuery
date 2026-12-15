"""FastAPI application factory.

Run locally with ``uv run uvicorn app.main:app --reload`` from ``backend/``.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import connections, health, query, uploads
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.services.container import build_services

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI app.

    Args:
        settings: Settings to use. Defaults to the environment; tests pass their own.

    Returns:
        A configured app. Connections and the HTTP client are opened in the lifespan.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = build_services(settings)
        app.state.registry = services.registry
        app.state.retrieval = services.retrieval
        app.state.onboarding = services.onboarding
        app.state.uploads = services.uploads
        app.state.http_client = httpx.AsyncClient()
        logger.info("Easy Query %s started (%s)", __version__, settings.app_env)
        try:
            yield
        finally:
            await app.state.http_client.aclose()
            services.close()

    app = FastAPI(
        title="Easy Query API",
        version=__version__,
        description="Ask a database questions in plain English. Reads run immediately.",
        lifespan=lifespan,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(query.router)
    app.include_router(connections.router)
    app.include_router(uploads.router)
    return app


app = create_app()
