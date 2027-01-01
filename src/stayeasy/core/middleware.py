"""HTTP middleware for correlation IDs and safe structured access logging."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from stayeasy.core.logging import correlation_id_var

logger = logging.getLogger("stayeasy.http")

CORRELATION_HEADER = "X-Correlation-ID"
REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_CID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _resolve_correlation_id(request: Request) -> str:
    candidate = request.headers.get(CORRELATION_HEADER) or request.headers.get(REQUEST_ID_HEADER)
    if candidate and _SAFE_CID_PATTERN.match(candidate.strip()):
        return candidate.strip()
    return str(uuid.uuid4())


def request_route_template(request: Request) -> str:
    """Use the registered route rather than logging caller-supplied path segments."""
    template = getattr(request.scope.get("route"), "path_format", None)
    return template if isinstance(template, str) else "<unmatched>"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assign correlation ID per request and emit safe structured completion logs.

    Intentionally never logs request/response bodies, authorization headers,
    cookies, or query strings to prevent accidental secret/PII leakage.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        correlation_id = _resolve_correlation_id(request)
        request.state.correlation_id = correlation_id
        token = correlation_id_var.set(correlation_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.error(
                "http_request_failed",
                extra={
                    "event": "http_request_failed",
                    "method": request.method,
                    "path": request_route_template(request),
                    "duration_ms": duration_ms,
                },
            )
            raise
        else:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            response.headers[CORRELATION_HEADER] = correlation_id
            logger.info(
                "http_request_completed",
                extra={
                    "event": "http_request_completed",
                    "method": request.method,
                    "path": request_route_template(request),
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            return response
        finally:
            correlation_id_var.reset(token)
