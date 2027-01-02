"""Domain exception hierarchy and consistent FastAPI error handling."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import (
    DataError,
    IntegrityError,
    InterfaceError,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.exc import (
    TimeoutError as SQLAlchemyTimeoutError,
)
from starlette.exceptions import HTTPException as StarletteHTTPException

from stayeasy.core.logging import correlation_id_var

logger = logging.getLogger(__name__)


class StayEasyError(Exception):
    """Base application error serialized into a consistent JSON envelope."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details


class BadRequestError(StayEasyError):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "bad_request"


class UnauthorizedError(StayEasyError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "unauthorized"


class ForbiddenError(StayEasyError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"


class NotFoundError(StayEasyError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class ConflictError(StayEasyError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class IdempotencyConflictError(ConflictError):
    code = "idempotency_key_reused"


class TooManyRequestsError(StayEasyError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "too_many_requests"

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: int | None = None,
        code: str | None = None,
        details: Any | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)
        self.retry_after_seconds = retry_after_seconds


class DatabaseUnavailableError(StayEasyError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "database_unavailable"


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any | None = None,
    headers: dict[str, str] | None = None,
    correlation_id: str | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
            "correlation_id": correlation_id or correlation_id_var.get(),
        }
    }
    if details is not None:
        body["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=body, headers=headers)


def _operational_error_outcome(sqlstate: str | None) -> tuple[int, str, str]:
    """Separate contention and capacity limits from a database that cannot be reached."""
    if sqlstate in ("40001", "40P01", "55P03"):
        return (
            status.HTTP_409_CONFLICT,
            "concurrent_update",
            "Another operation is changing the same record. Please retry.",
        )
    if sqlstate == "57014":
        return (
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "database_statement_timeout",
            "The database operation took too long and was cancelled.",
        )
    if sqlstate == "53300":
        return (
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "database_connections_exhausted",
            "Database service is temporarily busy. Please retry shortly.",
        )
    return (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "database_unavailable",
        "Database service is currently unavailable.",
    )


def _extract_pg_sqlstate(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None)
    if isinstance(sqlstate, str):
        return sqlstate
    pgcode = getattr(orig, "pgcode", None)
    if isinstance(pgcode, str):
        return pgcode
    return None


def _is_connection_limit(exc: BaseException) -> bool:
    """A refused login carries no SQLSTATE, so recognize the server's own wording."""
    text = str(getattr(exc, "orig", "")).lower()
    return "too many clients" in text or "remaining connection slots" in text


def _extract_pg_constraint_name(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    if isinstance(name, str) and name:
        return name
    return None


def register_exception_handlers(app: FastAPI) -> None:
    """Attach safe, uniform exception handlers to the FastAPI application."""

    @app.exception_handler(StayEasyError)
    async def handle_stayeasy_error(_request: Request, exc: StayEasyError) -> JSONResponse:
        headers: dict[str, str] | None = None
        if exc.status_code == 401:
            headers = {"WWW-Authenticate": "Bearer"}
        elif isinstance(exc, TooManyRequestsError) and exc.retry_after_seconds is not None:
            headers = {"Retry-After": str(max(1, exc.retry_after_seconds))}
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return _error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="validation_error",
            message="Request validation failed.",
            details=safe_errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(
            status_code=exc.status_code,
            code=f"http_{exc.status_code}",
            message=str(exc.detail) if exc.detail else "Request failed.",
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity_error(_request: Request, exc: IntegrityError) -> JSONResponse:
        sqlstate = _extract_pg_sqlstate(exc)
        logger.warning(
            "database_integrity_violation",
            extra={"event": "database_integrity_violation", "sqlstate": sqlstate},
        )
        if sqlstate == "23P01" and _extract_pg_constraint_name(exc) in (
            None,
            "ex_room_allocations_no_active_overlap",
        ):
            return _error_response(
                status_code=status.HTTP_409_CONFLICT,
                code="room_allocation_conflict",
                message="The requested room is already allocated for overlapping dates.",
            )
        if sqlstate == "23505":
            cname = _extract_pg_constraint_name(exc)
            if cname == "uq_stay_room_assignments_active_room":
                return _error_response(
                    status_code=status.HTTP_409_CONFLICT,
                    code="room_currently_occupied",
                    message="The selected room is already occupied by an active stay.",
                )
            if cname in ("uq_stay_room_assignments_active_stay", "uq_stays_booking_id"):
                return _error_response(
                    status_code=status.HTTP_409_CONFLICT,
                    code="stay_already_active",
                    message="This reservation already has an active stay or room assignment.",
                )
            return _error_response(
                status_code=status.HTTP_409_CONFLICT,
                code="duplicate_record",
                message="A record with the same unique identifier already exists.",
            )
        if sqlstate in ("23503", "23001"):
            return _error_response(
                status_code=status.HTTP_409_CONFLICT,
                code="reference_conflict",
                message="The operation references a missing or in-use record.",
            )
        if sqlstate == "23514":
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="constraint_violation",
                message="One or more values violate business integrity rules.",
            )
        if sqlstate == "23502":
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="missing_required_field",
                message="A required value is missing.",
            )
        return _error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="integrity_conflict",
            message="The request conflicts with existing data constraints.",
        )

    @app.exception_handler(SQLAlchemyTimeoutError)
    async def handle_pool_timeout(_request: Request, _exc: SQLAlchemyTimeoutError) -> JSONResponse:
        logger.error(
            "database_pool_exhausted",
            extra={"event": "database_pool_exhausted"},
        )
        return _error_response(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_pool_exhausted",
            message="Database service is temporarily busy. Please retry shortly.",
        )

    @app.exception_handler(ProgrammingError)
    async def handle_programming_error(_request: Request, exc: ProgrammingError) -> JSONResponse:
        sqlstate = _extract_pg_sqlstate(exc)
        logger.error(
            "database_programming_error",
            extra={"event": "database_programming_error", "sqlstate": sqlstate},
        )
        if sqlstate == "42501":
            return _error_response(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="database_permission_error",
                message="Database operation is not permitted for the current service role.",
            )
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_error",
            message="An unexpected database error occurred.",
        )

    @app.exception_handler(DataError)
    async def handle_data_error(_request: Request, exc: DataError) -> JSONResponse:
        logger.warning(
            "database_data_error",
            extra={"event": "database_data_error", "sqlstate": _extract_pg_sqlstate(exc)},
        )
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_value",
            message="One or more values are outside the supported range or format.",
        )

    @app.exception_handler(InterfaceError)
    @app.exception_handler(OperationalError)
    async def handle_operational_error(_request: Request, exc: Exception) -> JSONResponse:
        sqlstate = _extract_pg_sqlstate(exc)
        if sqlstate is None and _is_connection_limit(exc):
            sqlstate = "53300"
        status_code, code, message = _operational_error_outcome(sqlstate)
        logger.error(
            "database_operational_error",
            extra={
                "event": "database_operational_error",
                "error_type": type(exc).__name__,
                "sqlstate": sqlstate,
                "error_code": code,
                # No statement means the failure happened while opening a connection.
                "during_connect": getattr(exc, "statement", None) is None,
            },
        )
        return _error_response(status_code=status_code, code=code, message=message)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        correlation_id = getattr(request.state, "correlation_id", None)
        token = correlation_id_var.set(correlation_id)
        try:
            logger.error(
                "unhandled_exception",
                extra={"event": "unhandled_exception", "error_type": type(exc).__name__},
            )
        finally:
            correlation_id_var.reset(token)
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_error",
            message="An unexpected internal error occurred.",
            correlation_id=correlation_id,
            headers={"X-Correlation-ID": correlation_id} if correlation_id else None,
        )
