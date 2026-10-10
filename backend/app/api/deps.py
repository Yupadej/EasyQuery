"""FastAPI dependencies shared by routers."""

from typing import Annotated, cast

import httpx
from fastapi import Depends, Request

from app.core.config import Settings
from app.db.registry import ConnectionRegistry


def get_app_settings(request: Request) -> Settings:
    """Return the settings the app was created with."""
    return cast(Settings, request.app.state.settings)


def get_registry(request: Request) -> ConnectionRegistry:
    """Return the app's connection registry."""
    return cast(ConnectionRegistry, request.app.state.registry)


def get_http_client(request: Request) -> httpx.AsyncClient:
    """Return the shared outbound HTTP client."""
    return cast(httpx.AsyncClient, request.app.state.http_client)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RegistryDep = Annotated[ConnectionRegistry, Depends(get_registry)]
HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]
