"""Shared OpenAPI error contract schemas."""

from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Consistent error detail payload returned by global exception handlers."""

    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Safe human-readable error description.")
    correlation_id: str | None = Field(
        default=None,
        description="Request correlation ID propagated from header or generated.",
    )
    details: Any | None = Field(
        default=None,
        description="Optional safe structured validation or conflict metadata.",
    )


class ErrorResponse(BaseModel):
    """Top-level error response envelope."""

    error: ErrorDetail


COMMON_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Bad request or business rule violation."},
    401: {"model": ErrorResponse, "description": "Authentication required or session invalid."},
    403: {"model": ErrorResponse, "description": "Insufficient permissions."},
    404: {"model": ErrorResponse, "description": "Requested resource not found."},
    409: {"model": ErrorResponse, "description": "Conflict with existing data or state."},
    422: {"model": ErrorResponse, "description": "Request validation failed."},
    500: {"model": ErrorResponse, "description": "Unexpected internal error (sanitized)."},
    503: {"model": ErrorResponse, "description": "Database dependency unavailable."},
}
