"""Describe the documented API from the same dependencies the application runs."""

from collections.abc import Iterator
from copy import deepcopy
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

from stayeasy import __version__
from stayeasy.api.deps import AccessRequirement
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS

_TAG_NOTES = {
    "Authentication & Staff": "Permissions are resolved live. Responses omit password hashes.",
    "Audit": "Only permitted target types are visible. Audit values are redacted.",
    "Property & Rooms": "Room inventory belongs to the single configured property.",
    "Guests": "Guest profiles are reusable. Identification references are masked.",
    "Reservations & Bookings": "Room inventory uses hotel-local nights with exclusive departure.",
    "Stays & Operations": "Occupancy is tracked separately from planned reservation dates.",
    "Availability & Dashboard": "Room availability uses local nights and exclusive departure.",
    "Dashboard & Search": "Results are limited by the caller's domain and field permissions.",
    "Payments": "Room monetary values are exact decimals. Corrections preserve the original entry.",
    "Reports": "Room report dates are interpreted in the configured property's local timezone.",
    "Banquet": "Hall inventory, layouts and rates are scoped to the single hotel.",
    "Banquet scheduling": "Effective intervals include setup and cleanup and exclude the end.",
    "Banquet bookings and customers": "Provisional events do not reserve hall capacity.",
    "Banquet financials": "The banquet ledger uses exact decimals and retains original entries.",
    "Banquet reporting": "Periods follow the property's timezone and use an exclusive instant end.",
}

_OPERATION_NOTES = {
    "/auth/login": (
        "Login requires active staff and normalized email. Use the returned bearer until "
        "expires_at or revocation. Throttled login returns 429 with Retry-After."
    ),
    "/auth/logout": "Revokes the current bearer session. A later sign-in issues a new session.",
    "/auth/change-password": "Requires the caller's current password. Sign in again afterward.",
    "/staff/{staff_id}/activate": "Reactivation preserves the role and password. Sign in again.",
    "/staff/{staff_id}/deactivate": "Deactivation preserves account history and revokes sessions.",
    "/staff/{staff_id}/reset-password": (
        "Use HTTPS and an approved private handoff. Earlier sessions and passwords are invalidated."
    ),
    "/staff/{staff_id}/roles": (
        "Assign only manager and receptionist roles. Changes revoke existing sessions."
    ),
    "/staff/{staff_id}/permissions": (
        "A per-user deny takes priority. Allow requires an approved and configured role grant."
    ),
    "/staff/{staff_id}/revoke-sessions": (
        "Administrators may revoke their own sessions or sessions of non-administrative staff. "
        "A subsequent valid sign-in can issue a new session."
    ),
    "/roles/{role_code}/permissions": (
        "Only manager and receptionist roles can change. Additions must match the approved policy."
    ),
    "/audit-logs": (
        "Account and authorization events require the admin role, staff.read, and audit.read."
    ),
    "/rooms/{room_id}/operational-condition": "This change does not rewrite physical occupancy.",
    "/reservations/{booking_id}/check-in": "Requires an eligible reservation and available room.",
    "/stays/{stay_id}/transfer-room": (
        "Changes the physical room and preserves previous occupancy and agreed reservation pricing."
    ),
    "/stays/{stay_id}/check-out": (
        "An unsettled checkout requires the manager override permission and a documented reason."
    ),
    "/reports/check-outs": ("Settlement fields require reports.outstanding.read or payments.read."),
    "/dashboard/combined": (
        "Room and banquet sections require dashboard.read and banquet.dashboard.read respectively. "
        "Each financial section also requires its own financial dashboard grant. Combined totals "
        "are available by currency when both sections are permitted."
    ),
    "/banquet/availability": "Checks operating hours, dated blocks, buffers and live occupancy.",
    "/banquet/bookings": (
        "Direct confirmation requires banquet.bookings.confirm. Customer-name, phone and email "
        "filters require banquet.customers.read. Phone and email filters also require "
        "banquet.customers.contacts.read."
    ),
    "/banquet/customers": "Phone and email filters require banquet.customers.contacts.read.",
    "/banquet/customers/{customer_id}": "Contact details require banquet.customers.contacts.read.",
    "/banquet/customers/{customer_id}/bookings": (
        "Requires banquet.customers.read. Phone and email filters also require "
        "banquet.customers.contacts.read. Financial expansion requires banquet.financial.read."
    ),
    "/banquet/bookings/{booking_id}": (
        "Booking detail includes a settlement summary when the caller has banquet.financial.read."
    ),
    "/banquet/bookings/{booking_id}/confirm": (
        "Allocates the hall atomically. A conflicting allocation returns 409."
    ),
    "/banquet/bookings/{booking_id}/reschedule": (
        "Updates the planned event and its allocation atomically when applicable."
    ),
    "/banquet/bookings/{booking_id}/change-hall": (
        "Revalidates capacity and availability. Requires an event that has yet to start."
    ),
    "/banquet/bookings/{booking_id}/start": (
        "Records actual commencement. An event already occupying the hall prevents another start."
    ),
    "/banquet/bookings/{booking_id}/complete": (
        "Records actual completion and cleanup. Unknown and outstanding balances are preserved."
    ),
    "/banquet/bookings/{booking_id}/hall-charge": (
        "Record the agreed total in the snapshotted currency. Supported pricing bases use manual "
        "agreement."
    ),
    "/banquet/bookings/{booking_id}/balance": (
        "An unposted agreed hall total leaves settlement unknown even when an advance exists."
    ),
    "/banquet/bookings/{booking_id}/due-date": (
        "Use null to clear the agreed date. Overdue status uses the property's local date."
    ),
    "/banquet/payments/{payment_id}/refund": (
        "Record an already completed refund with a reason, up to the eligible receipt balance."
    ),
    "/banquet/payments/{payment_id}/reverse": (
        "Reverse the entire unrefunded receipt with a reason. The original receipt is retained."
    ),
    "/banquet/calendar": "Customer expansion requires banquet.customers.read.",
    "/banquet/dashboard/upcoming-events": "Customer expansion requires banquet.customers.read.",
    "/banquet/search": (
        "Customer filters require banquet.customers.read. Phone and email also require "
        "banquet.customers.contacts.read. Settlement filters require banquet.financial.read."
    ),
    "/banquet/reports/bookings": "A customer ID filter requires banquet.customers.read.",
    "/banquet/reports/utilisation": (
        "Scheduled, buffered and actual occupancy are calculated separately. Percentages are null "
        "when available capacity is zero."
    ),
    "/banquet/reports/outstanding-balances": (
        "Customer filtering and customer details require banquet.customers.read."
    ),
}

_ACCOUNT_METHOD_NOTES = {
    ("/staff", "GET"): (
        "Orders by full name then account UUID. Search matches a name or login-email substring."
    ),
    ("/staff", "POST"): (
        "Creates an active manager or receptionist. The normalized email must be unique. "
        "A duplicate returns 409. Passwords use the configured policy and a private handoff."
    ),
    (
        "/staff/{staff_id}",
        "PATCH",
    ): "Send only full_name. Use the dedicated lifecycle routes for security changes.",
}

_ERROR_EXAMPLES = {
    "401": ("authentication_required", "Authentication required."),
    "403": ("insufficient_permissions", "You do not have permission to perform this action."),
    "422": ("validation_error", "Request validation failed."),
    "429": ("login_throttled", "Too many failed login attempts. Please wait before trying again."),
    "500": ("internal_error", "An unexpected error occurred."),
}

_RESPONSE_HEADERS = {
    "X-Correlation-ID": {
        "description": "Identifier for request tracing and support.",
        "schema": {"type": "string", "maxLength": 64},
    }
}


def _requirements(dependant: Dependant) -> Iterator[AccessRequirement]:
    requirement = getattr(dependant.call, "stayeasy_access", None)
    if isinstance(requirement, AccessRequirement):
        yield requirement
    for child in dependant.dependencies:
        yield from _requirements(child)


def _describe_access(operation: dict[str, Any], dependant: Dependant) -> str:
    requirements = list(dict.fromkeys(_requirements(dependant)))
    authenticated = bool(operation.get("security"))
    seeded_roles = [
        role.value
        for role, grants in PROVISIONAL_ROLE_PERMISSIONS.items()
        if authenticated
        and all(
            all(value in grants for value in check.values)
            if check.mode == "all_permissions"
            else any(value in grants or value == role for value in check.values)
            for check in requirements
        )
    ]
    operation["x-stayeasy-access"] = {
        "authentication": "bearer" if authenticated else "public",
        "requirements": [
            {"mode": check.mode, "values": [value.value for value in check.values]}
            for check in requirements
        ],
        "default_roles": seeded_roles,
    }
    if not authenticated:
        return "Public endpoint."
    lines = ["Requires an active staff bearer session."]
    for check in requirements:
        codes = ", ".join(f"`{value.value}`" for value in check.values)
        label = {
            "all_permissions": "All permissions",
            "any_permission": "Any permission",
            "any_role": "Any role",
        }[check.mode]
        lines.append(f"{label} required from {codes}.")
    return " ".join(lines)


def _describe_parameters(operation: dict[str, Any], has_replay: bool) -> list[str]:
    query_names = set()
    for parameter in operation.get("parameters", []):
        name = parameter["name"]
        if parameter["in"] == "query":
            query_names.add(name)
        if name == "Idempotency-Key":
            parameter.setdefault(
                "description",
                "Use a unique value for each intended action. Reuse the key with identical inputs "
                "when retrying. Reusing it for different inputs returns 409.",
            )
            if has_replay:
                parameter["description"] += " A replay returns 200 with X-Idempotency-Replayed."
    parts = []
    filters = sorted(query_names - {"limit", "offset", "sort_by", "sort_dir"})
    if filters:
        parts.append("Query options include " + ", ".join(f"`{name}`" for name in filters) + ".")
    if {"limit", "offset"} <= query_names:
        parts.append("Use `limit` and a zero-based `offset` to page through results.")
    if {"sort_by", "sort_dir"} <= query_names:
        parts.append("Use `sort_by` and `sort_dir` to change the order.")
    return parts


def _add_response_examples(
    operation: dict[str, Any], schemas: dict[str, Any], path: str, has_replay: bool
) -> None:
    responses = operation["responses"]
    if has_replay and "201" in responses and "200" not in responses:
        responses["200"] = deepcopy(responses["201"])
        responses["200"]["description"] = "Previously committed result returned on replay."
    for status, response in responses.items():
        headers = response.setdefault("headers", {})
        headers.update(_RESPONSE_HEADERS)
        if status == "401":
            headers["WWW-Authenticate"] = {"schema": {"type": "string", "const": "Bearer"}}
        if has_replay and status == "200":
            headers["X-Idempotency-Replayed"] = {
                "description": "Present on a replay of an already committed operation.",
                "schema": {"type": "string", "const": "true"},
            }
        media = response.get("content", {}).get("application/json")
        if media is None:
            continue
        ref = media.get("schema", {}).get("$ref", "").rsplit("/", 1)[-1]
        if ref == "ErrorResponse" and status in _ERROR_EXAMPLES:
            if path == "/auth/login" and status == "401":
                code, message = "invalid_credentials", "Invalid email or password."
            elif status in {"401", "403"} and not operation.get("security"):
                continue
            else:
                code, message = _ERROR_EXAMPLES[status]
            media.setdefault(
                "example",
                {
                    "error": {
                        "code": code,
                        "message": message,
                        "correlation_id": "example-request",
                    }
                },
            )
        if (
            ref == "ErrorResponse"
            and path == "/staff"
            and status == "409"
            and "requestBody" in operation
        ):
            media.setdefault(
                "example",
                {
                    "error": {
                        "code": "duplicate_email",
                        "message": "A staff account with this email already exists.",
                        "correlation_id": "example-request",
                    }
                },
            )
        required = schemas.get(ref, {}).get("required", [])
        if set(required) == {"items", "total", "limit", "offset"}:
            media.setdefault("example", {"items": [], "total": 0, "limit": 25, "offset": 0})
        if path == "/health/live" and status == "200":
            media.setdefault(
                "example",
                {
                    "status": "ok",
                    "service": "StayEasy API",
                    "version": __version__,
                    "environment": "test",
                },
            )
        if path == "/health/ready" and status == "503":
            media.setdefault(
                "example",
                {
                    "status": "degraded",
                    "database": "unavailable",
                    "detail": "Database connection unavailable.",
                },
            )


def install_openapi_contract(app: FastAPI, api_prefix: str) -> None:
    """Enrich the cached FastAPI schema without changing routing or operation IDs."""
    original_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        spec = original_openapi()
        for context in iter_route_contexts(app.routes):
            if not isinstance(context.route, APIRoute) or not context.include_in_schema:
                continue
            path = context.path_format or context.route.path_format
            relative_path = path.removeprefix(api_prefix)
            for method in context.route.methods or ():
                operation = spec["paths"].get(path, {}).get(method.lower())
                if not operation or "x-stayeasy-access" in operation:
                    continue
                parts = [operation.get("description") or operation["summary"].rstrip(".") + "."]
                if note := _TAG_NOTES.get(operation["tags"][0]):
                    parts.append(note)
                if note := _OPERATION_NOTES.get(relative_path):
                    parts.append(note)
                if note := _ACCOUNT_METHOD_NOTES.get((relative_path, method)):
                    parts.append(note)
                has_replay = not relative_path.startswith("/banquet/") and any(
                    p["name"] == "Idempotency-Key" for p in operation.get("parameters", [])
                )
                parts.extend(_describe_parameters(operation, has_replay))
                parts.append(_describe_access(operation, context.dependant))
                operation["description"] = "\n\n".join(parts)
                _add_response_examples(
                    operation, spec["components"]["schemas"], relative_path, has_replay
                )
        return spec

    # FastAPI intentionally supports replacing this per-instance callback.
    app.openapi = openapi  # type: ignore[method-assign]
