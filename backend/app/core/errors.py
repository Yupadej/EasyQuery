"""Application errors and the JSON shape every error response uses.

Every error leaves the API as ``{"error": {"code": ..., "message": ...}}`` so the
frontend has one format to handle. Unexpected exceptions never leak internals.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for errors that are safe to show to the client."""

    status_code: int = 400
    code: str = "bad_request"

    def __init__(self, message: str) -> None:
        """Create the error with a client-safe message."""
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    """A requested resource does not exist."""

    status_code = 404
    code = "not_found"


class ServiceUnavailableError(AppError):
    """A dependency such as the database or the LLM is unreachable."""

    status_code = 503
    code = "service_unavailable"


def error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    """Build the standard error payload."""
    return {"error": {"code": code, "message": message}}


async def _handle_app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - narrowing for the type checker
    return JSONResponse(status_code=exc.status_code, content=error_body(exc.code, exc.message))


async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s", type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content=error_body("internal_error", "Something went wrong. Check the server logs."),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the error handlers to an app."""
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(Exception, _handle_unexpected)
