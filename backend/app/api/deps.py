"""FastAPI dependencies shared by routers."""

from typing import Annotated, cast

import httpx
from fastapi import Depends, Request

from app.core.config import Settings
from app.db.registry import ConnectionRegistry
from app.services.llm import LLMProvider, build_provider
from app.services.onboarding import OnboardingService
from app.services.query import RetrievalService
from app.services.uploads import UploadService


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


def get_retrieval(request: Request) -> RetrievalService:
    """Return the app's retrieval service (caches indexes per connection)."""
    return cast(RetrievalService, request.app.state.retrieval)


def get_llm(settings: SettingsDep, client: HttpClientDep) -> LLMProvider:
    """Return the LLM provider selected by ``LLM_PROVIDER``. Tests override this."""
    return build_provider(settings, client)


RetrievalDep = Annotated[RetrievalService, Depends(get_retrieval)]
LLMDep = Annotated[LLMProvider, Depends(get_llm)]


def get_current_user(settings: SettingsDep) -> str:
    """Who is asking. Single local user until logins arrive; then only this changes."""
    return settings.local_user


def get_onboarding(request: Request) -> OnboardingService:
    """Return the app's onboarding service."""
    return cast(OnboardingService, request.app.state.onboarding)


def get_uploads(request: Request) -> UploadService:
    """Return the app's upload service."""
    return cast(UploadService, request.app.state.uploads)


UserDep = Annotated[str, Depends(get_current_user)]
OnboardingDep = Annotated[OnboardingService, Depends(get_onboarding)]
UploadsDep = Annotated[UploadService, Depends(get_uploads)]
