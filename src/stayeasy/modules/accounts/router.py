"""HTTP endpoints for staff authentication, account management, and permissions."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from stayeasy.api.deps import CurrentActor, DbSession, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import (
    AuthenticatedActor,
    LoginRequest,
    LoginResponse,
    PermissionOverrideRequest,
    StaffUserCreate,
    StaffUserResponse,
    StaffUserUpdate,
)
from stayeasy.modules.accounts.service import (
    authenticate_staff,
    create_staff_user,
    get_staff_user,
    list_staff_users,
    revoke_session,
    set_permission_override,
    to_staff_response,
    update_staff_user,
)

router = APIRouter(tags=["Accounts"])


@router.post("/auth/login", response_model=LoginResponse, summary="Staff login")
def login(
    payload: LoginRequest,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginResponse:
    """Authenticate a staff member and return an opaque bearer session token."""
    return authenticate_staff(db, email=payload.email, password=payload.password, settings=settings)


@router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Staff logout",
)
def logout(actor: CurrentActor, db: DbSession) -> Response:
    """Revoke the caller's active session token."""
    revoke_session(db, actor=actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=StaffUserResponse, summary="Current staff profile")
def get_me(actor: CurrentActor, db: DbSession) -> StaffUserResponse:
    """Return the authenticated staff member's profile and effective permissions."""
    user = get_staff_user(db, actor.user_id)
    return to_staff_response(user)


@router.get(
    "/staff",
    response_model=PageResponse[StaffUserResponse],
    summary="List staff accounts",
)
def list_staff(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ACCOUNTS_VIEW))],
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[StaffUserResponse]:
    users, total = list_staff_users(db, is_active=is_active, limit=limit, offset=offset)
    return PageResponse(
        items=[to_staff_response(u) for u in users],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/staff",
    response_model=StaffUserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create staff account",
)
def create_staff(
    payload: StaffUserCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ACCOUNTS_MANAGE))],
) -> StaffUserResponse:
    user = create_staff_user(db, payload=payload, actor=actor)
    return to_staff_response(user)


@router.patch(
    "/staff/{user_id}",
    response_model=StaffUserResponse,
    summary="Update staff account",
)
def update_staff(
    user_id: uuid.UUID,
    payload: StaffUserUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ACCOUNTS_MANAGE))],
) -> StaffUserResponse:
    user = update_staff_user(db, user_id=user_id, payload=payload, actor=actor)
    return to_staff_response(user)


@router.put(
    "/staff/{user_id}/permissions",
    response_model=StaffUserResponse,
    summary="Set per-user permission override",
)
def override_permission(
    user_id: uuid.UUID,
    payload: PermissionOverrideRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ACCOUNTS_MANAGE))],
) -> StaffUserResponse:
    user = set_permission_override(db, user_id=user_id, payload=payload, actor=actor)
    return to_staff_response(user)
