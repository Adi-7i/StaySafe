"""Shared FastAPI dependencies for DB sessions, authentication, and authorization."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from stayeasy.core.database import get_db
from stayeasy.core.exceptions import ForbiddenError, UnauthorizedError
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.accounts.service import resolve_actor_from_token

bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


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
    """Resolve authenticated staff actor from a validated bearer token."""
    return resolve_actor_from_token(db, token)


CurrentActor = Annotated[AuthenticatedActor, Depends(get_current_actor)]


def require_permissions(
    *required: Permission,
) -> Callable[[AuthenticatedActor], AuthenticatedActor]:
    """Build a dependency verifying the caller holds all specified permissions."""

    def _checker(actor: CurrentActor) -> AuthenticatedActor:
        missing = [perm.value for perm in required if not actor.has_permission(perm)]
        if missing:
            raise ForbiddenError(
                "You do not have permission to perform this action.",
                code="insufficient_permissions",
                details={"missing_permissions": missing},
            )
        return actor

    return _checker
