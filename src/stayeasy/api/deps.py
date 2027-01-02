"""Shared FastAPI dependencies for DB sessions, authentication, and RBAC."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.core.exceptions import ForbiddenError, UnauthorizedError
from stayeasy.core.middleware import request_route_template
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.accounts.service import resolve_actor_from_token
from stayeasy.modules.audit.service import record_audit

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Opaque staff session issued by login. Expiry and revocation are checked live.",
)

DbSession = Annotated[Session, Depends(get_db, scope="function")]


@dataclass(frozen=True)
class AccessRequirement:
    mode: Literal["all_permissions", "any_permission", "any_role"]
    values: tuple[Permission | StaffRole, ...]


def require_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    """Validate Bearer Authorization header before acquiring a database session."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Authentication required.", code="authentication_required")
    return credentials.credentials


def get_current_actor(
    token: Annotated[str, Depends(require_bearer_token)],
    db: DbSession,
) -> AuthenticatedActor:
    """Resolve active authenticated staff actor & live RBAC permissions."""
    return resolve_actor_from_token(db, token)


CurrentActor = Annotated[AuthenticatedActor, Depends(get_current_actor)]
require_active_staff = CurrentActor


def _record_access_denied(
    db: Session,
    *,
    actor: AuthenticatedActor,
    request: Request,
    reason: str,
    details: dict[str, object],
) -> None:
    path = request_route_template(request)
    logger.warning(
        "access_denied",
        extra={
            "event": "auth.access_denied",
            "actor_id": str(actor.user_id),
            "path": path,
            "method": request.method,
            "reason": reason,
        },
    )
    try:
        record_audit(
            db,
            actor_id=actor.user_id,
            action="auth.access_denied",
            target_type="endpoint",
            target_id=f"{request.method} {path}"[:64],
            new_values={"reason": reason, **details},
        )
        db.commit()
    except Exception:
        # Never mask a 403 authorization rejection if audit persistence fails.
        db.rollback()


def require_permissions(
    *required: Permission,
) -> Callable[[Request, AuthenticatedActor, Session], AuthenticatedActor]:
    """Deny-by-default dependency verifying caller holds ALL required permissions."""

    def _checker(
        request: Request,
        actor: CurrentActor,
        db: DbSession,
    ) -> AuthenticatedActor:
        missing = [perm.value for perm in required if not actor.has_permission(perm)]
        if missing:
            _record_access_denied(
                db,
                actor=actor,
                request=request,
                reason="missing_permissions",
                details={"missing_permissions": missing},
            )
            raise ForbiddenError(
                "You do not have permission to perform this action.",
                code="insufficient_permissions",
                details={"missing_permissions": missing},
            )
        return actor

    _checker.__dict__["stayeasy_access"] = AccessRequirement("all_permissions", required)
    return _checker


def require_any_permission(
    *options: Permission,
) -> Callable[[Request, AuthenticatedActor, Session], AuthenticatedActor]:
    """Verify caller holds at least one of the specified permissions."""

    def _checker(
        request: Request,
        actor: CurrentActor,
        db: DbSession,
    ) -> AuthenticatedActor:
        if not any(actor.has_permission(perm) for perm in options):
            required_list = [perm.value for perm in options]
            _record_access_denied(
                db,
                actor=actor,
                request=request,
                reason="missing_any_permission",
                details={"required_any": required_list},
            )
            raise ForbiddenError(
                "You do not have permission to perform this action.",
                code="insufficient_permissions",
                details={"required_any": required_list},
            )
        return actor

    _checker.__dict__["stayeasy_access"] = AccessRequirement("any_permission", options)
    return _checker


def require_roles(
    *allowed_roles: StaffRole,
) -> Callable[[Request, AuthenticatedActor, Session], AuthenticatedActor]:
    """Verify caller holds at least one of the listed roles (use permissions first)."""

    def _checker(
        request: Request,
        actor: CurrentActor,
        db: DbSession,
    ) -> AuthenticatedActor:
        if not any(actor.has_role(role) for role in allowed_roles):
            expected = [role.value for role in allowed_roles]
            _record_access_denied(
                db,
                actor=actor,
                request=request,
                reason="missing_role",
                details={"allowed_roles": expected},
            )
            raise ForbiddenError(
                "You do not have the required role for this action.",
                code="insufficient_role",
            )
        return actor

    _checker.__dict__["stayeasy_access"] = AccessRequirement("any_role", allowed_roles)
    return _checker
