"""Health endpoints: liveness and readiness."""

import asyncio

from fastapi import APIRouter, Response, status

from app import __version__
from app.api.deps import HttpClientDep, RegistryDep, SettingsDep
from app.models.health import HealthResponse, ReadinessResponse
from app.services.health import check_database, check_llm

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("", response_model=HealthResponse)
async def liveness(settings: SettingsDep) -> HealthResponse:
    """Report that the API process is running."""
    return HealthResponse(version=__version__, environment=settings.app_env)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "A dependency is down"}},
)
async def readiness(
    response: Response,
    settings: SettingsDep,
    registry: RegistryDep,
    client: HttpClientDep,
) -> ReadinessResponse:
    """Check the built-in database(s) and the LLM. Returns 503 if any check fails."""
    # Only connections the app itself depends on; a user's own database being down
    # does not make Easy Query unready (test those with /api/connections/{name}/test).
    names = [n for n in registry.names() if registry.entry(n).source == "env"]
    checks = [check_database(name, registry.engine(name)) for name in names]
    checks.append(check_llm(settings, client))
    components = list(await asyncio.gather(*checks))

    ready = all(component.status == "ok" for component in components)
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="ready" if ready else "not_ready", components=components)
