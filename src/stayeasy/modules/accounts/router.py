"""HTTP endpoints for authentication, staff management, and RBAC."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from stayeasy.api.deps import CurrentActor, DbSession, require_permissions, require_roles
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.pagination import PageResponse
from stayeasy.core.schemas import ErrorResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import (
    AssignRolesRequest,
    AuthenticatedActor,
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    PasswordResetRequest,
    PermissionOverrideRequest,
    PermissionResponse,
    RolePermissionsUpdateRequest,
    RoleResponse,
    SessionsRevokedResponse,
    StaffAccountResponse,
    StaffUserCreate,
    StaffUserResponse,
    StaffUserUpdate,
)
from stayeasy.modules.accounts.service import (
    activate_staff_user,
    assign_staff_roles,
    authenticate_staff,
    change_own_password,
    create_staff_user,
    deactivate_staff_user,
    get_staff_user,
    list_permissions,
    list_roles,
    list_staff_users,
    reset_staff_password,
    revoke_session,
    revoke_staff_sessions,
    set_permission_override,
    to_staff_account_response,
    to_staff_response,
    update_role_permissions,
    update_staff_user,
)

router = APIRouter(tags=["Authentication & Staff"])
administrator_required = Depends(require_roles(StaffRole.ADMIN))


def _client_ip(request: Request, settings: Settings) -> str | None:
    """Use direct peer IP; never trust forwarded headers unless explicitly configured."""
    direct_ip = request.client.host if request.client else None
    if settings.trust_proxy_headers and direct_ip and direct_ip in settings.trusted_proxy_ips_list:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",", 1)[0].strip()
    return direct_ip


@router.post(
    "/auth/login",
    response_model=LoginResponse,
    summary="Staff login",
    responses={
        429: {
            "model": ErrorResponse,
            "description": "Failed login attempts exceeded the retry limit.",
            "headers": {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
        }
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginResponse:
    """Authenticate a staff member with Argon2id and issue an opaque bearer session."""
    return authenticate_staff(
        db,
        email=payload.email,
        password=payload.password,
        settings=settings,
        client_ip=_client_ip(request, settings),
    )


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
    """Return the authenticated staff member's profile, roles, and live permissions."""
    return to_staff_response(get_staff_user(db, actor.user_id))


@router.post(
    "/auth/change-password",
    response_model=SessionsRevokedResponse,
    summary="Change own password and revoke all active sessions",
)
def change_password(
    payload: ChangePasswordRequest,
    actor: CurrentActor,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionsRevokedResponse:
    revoked = change_own_password(
        db,
        actor=actor,
        current_password=payload.current_password,
        new_password=payload.new_password,
        settings=settings,
    )
    return SessionsRevokedResponse(sessions_revoked=revoked)


@router.get(
    "/staff",
    response_model=PageResponse[StaffAccountResponse],
    summary="List staff accounts",
    dependencies=[administrator_required],
)
def list_staff(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAFF_READ))],
    is_active: bool | None = Query(default=None, description="Filter by effective account status."),
    role: StaffRole | None = Query(default=None, description="Filter by assigned canonical role."),
    q: str | None = Query(
        default=None, max_length=150, description="Search display name or login email."
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[StaffAccountResponse]:
    users, total = list_staff_users(
        db, is_active=is_active, role=role, query=q, limit=limit, offset=offset
    )
    return PageResponse(
        items=[to_staff_account_response(u) for u in users],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/staff",
    response_model=StaffAccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create staff account",
    dependencies=[administrator_required],
)
def create_staff(
    payload: StaffUserCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAFF_CREATE))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StaffAccountResponse:
    user = create_staff_user(db, payload=payload, actor=actor, settings=settings)
    return to_staff_account_response(user)


@router.get(
    "/staff/{staff_id}",
    response_model=StaffAccountResponse,
    summary="Get staff account profile",
    dependencies=[administrator_required],
)
def read_staff(
    staff_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAFF_READ))],
) -> StaffAccountResponse:
    return to_staff_account_response(get_staff_user(db, staff_id))


@router.patch(
    "/staff/{staff_id}",
    response_model=StaffAccountResponse,
    summary="Update staff display name",
    dependencies=[administrator_required],
)
def update_staff(
    staff_id: uuid.UUID,
    payload: StaffUserUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAFF_UPDATE))],
) -> StaffAccountResponse:
    return to_staff_account_response(
        update_staff_user(db, user_id=staff_id, payload=payload, actor=actor)
    )


@router.post(
    "/staff/{staff_id}/activate",
    response_model=StaffAccountResponse,
    summary="Reactivate a manager or receptionist account",
    dependencies=[administrator_required],
)
def activate_staff(
    staff_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAFF_ACTIVATE))],
) -> StaffAccountResponse:
    return to_staff_account_response(activate_staff_user(db, user_id=staff_id, actor=actor))


@router.post(
    "/staff/{staff_id}/deactivate",
    response_model=StaffAccountResponse,
    summary="Deactivate a manager or receptionist account and revoke sessions",
    dependencies=[administrator_required],
)
def deactivate_staff(
    staff_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAFF_DEACTIVATE))],
) -> StaffAccountResponse:
    return to_staff_account_response(deactivate_staff_user(db, user_id=staff_id, actor=actor))


@router.post(
    "/staff/{staff_id}/reset-password",
    response_model=SessionsRevokedResponse,
    summary="Reset a manager or receptionist password",
    dependencies=[administrator_required],
)
def reset_password(
    staff_id: uuid.UUID,
    payload: PasswordResetRequest,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAFF_RESET_PASSWORD))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionsRevokedResponse:
    revoked = reset_staff_password(
        db,
        user_id=staff_id,
        new_password=payload.new_password,
        actor=actor,
        settings=settings,
    )
    return SessionsRevokedResponse(sessions_revoked=revoked)


@router.post(
    "/staff/{staff_id}/revoke-sessions",
    response_model=SessionsRevokedResponse,
    summary="Revoke all active sessions for a staff account",
    dependencies=[administrator_required],
)
def revoke_sessions(
    staff_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAFF_REVOKE_SESSIONS))
    ],
) -> SessionsRevokedResponse:
    revoked = revoke_staff_sessions(db, user_id=staff_id, actor=actor)
    return SessionsRevokedResponse(sessions_revoked=revoked)


@router.put(
    "/staff/{staff_id}/roles",
    response_model=StaffAccountResponse,
    summary="Replace roles assigned to a staff account",
    dependencies=[administrator_required],
)
def put_staff_roles(
    staff_id: uuid.UUID,
    payload: AssignRolesRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROLES_MANAGE))],
) -> StaffAccountResponse:
    return to_staff_account_response(
        assign_staff_roles(db, user_id=staff_id, payload=payload, actor=actor)
    )


@router.put(
    "/staff/{staff_id}/permissions",
    response_model=StaffAccountResponse,
    summary="Set per-user permission override",
    dependencies=[administrator_required],
)
def override_permission(
    staff_id: uuid.UUID,
    payload: PermissionOverrideRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROLES_MANAGE))],
) -> StaffAccountResponse:
    return to_staff_account_response(
        set_permission_override(db, user_id=staff_id, payload=payload, actor=actor)
    )


@router.get(
    "/roles",
    response_model=list[RoleResponse],
    summary="List RBAC roles with assigned permissions",
    dependencies=[administrator_required],
)
def read_roles(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROLES_READ))],
) -> list[RoleResponse]:
    return list_roles(db)


@router.get(
    "/permissions",
    response_model=list[PermissionResponse],
    summary="List granular permission catalog",
    dependencies=[administrator_required],
)
def read_permissions(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROLES_READ))],
) -> list[PermissionResponse]:
    return list_permissions(db)


@router.put(
    "/roles/{role_code}/permissions",
    response_model=RoleResponse,
    summary="Replace permissions assigned to a role",
    dependencies=[administrator_required],
)
def put_role_permissions(
    role_code: str,
    payload: RolePermissionsUpdateRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROLES_MANAGE))],
) -> RoleResponse:
    return update_role_permissions(db, role_code=role_code, payload=payload, actor=actor)
