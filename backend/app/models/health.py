"""Schemas for the health endpoints."""

from typing import Literal

from pydantic import BaseModel, Field

ComponentState = Literal["ok", "error"]


class HealthResponse(BaseModel):
    """Liveness: the process is up."""

    status: Literal["ok"] = "ok"
    version: str
    environment: str


class ComponentStatus(BaseModel):
    """Result of checking one dependency."""

    name: str = Field(description="Dependency checked, for example 'database:demo' or 'llm'.")
    status: ComponentState
    detail: str | None = Field(default=None, description="Human-readable reason or summary.")
    latency_ms: float | None = None


class ReadinessResponse(BaseModel):
    """Readiness: every dependency the app needs is reachable."""

    status: Literal["ready", "not_ready"]
    components: list[ComponentStatus]
