"""Business logic for Argon2id auth, RBAC, sessions, and staff management."""

import logging
import uuid
from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from stayeasy.core.security import (
    generate_opaque_token,
    hash_identifier,
    hash_opaque_token,
    hash_password,
    validate_password_policy,
    verify_and_check_rehash,
    verify_dummy_password,
)
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import (
    PermissionRecord,
    Role,
    RolePermission,
    StaffPermissionOverride,
    StaffRoleAssignment,
    StaffSession,
    StaffUser,
)
from stayeasy.modules.accounts.permissions import Permission, compute_effective_permissions
from stayeasy.modules.accounts.schemas import (
    AssignRolesRequest,
    AuthenticatedActor,
    LoginResponse,
    PermissionOverrideRequest,
    PermissionResponse,
    RolePermissionsUpdateRequest,
    RoleResponse,
    StaffUserCreate,
    StaffUserResponse,
    StaffUserUpdate,
)
from stayeasy.modules.accounts.throttling import (
    check_login_not_throttled,
    clear_login_attempts,
    record_failed_login_attempt,
)
from stayeasy.modules.audit.service import record_audit

logger = logging.getLogger(__name__)

_GENERIC_LOGIN_ERROR = "Invalid email or password."


def _staff_load_options() -> tuple[object, ...]:
    return (
        selectinload(StaffUser.permission_overrides),
        selectinload(StaffUser.role_assignments)
        .selectinload(StaffRoleAssignment.role)
        .selectinload(Role.permission_links)
        .selectinload(RolePermission.permission),
    )


def _get_assigned_roles(user: StaffUser) -> frozenset[StaffRole]:
    roles: set[StaffRole] = set()
    for assignment in user.role_assignments:
        try:
            roles.add(StaffRole(assignment.role.code))
        except ValueError:
            continue
    if not roles:
        roles.add(user.role)
    return frozenset(roles)


def get_effective_permissions(user: StaffUser) -> frozenset[Permission]:
    """Compute live effective permissions from normalized RBAC tables + overrides."""
    role_perms: set[Permission] = set()
    for assignment in user.role_assignments:
        for link in assignment.role.permission_links:
            try:
                role_perms.add(Permission(link.permission.code))
            except ValueError:
                continue

    granted: list[Permission] = []
    denied: list[Permission] = []
    for override in user.permission_overrides:
        try:
            perm = Permission(override.permission)
        except ValueError:
            continue
        if override.effect == "allow":
            granted.append(perm)
        elif override.effect == "deny":
            denied.append(perm)

    fallback_role = user.role if not user.role_assignments else None
    return compute_effective_permissions(
        fallback_role,
        role_permissions=role_perms,
        granted=granted,
        denied=denied,
    )


def to_staff_response(user: StaffUser) -> StaffUserResponse:
    """Serialize a StaffUser ORM instance without ever exposing password_hash."""
    roles = sorted(_get_assigned_roles(user), key=lambda r: r.value)
    perms = sorted(get_effective_permissions(user), key=lambda p: p.value)
    return StaffUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        roles=roles,
        is_active=user.is_active,
        last_login_at=user.last_login_at,
        password_changed_at=user.password_changed_at,
        deactivated_at=user.deactivated_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        effective_permissions=perms,
    )


def _hash_with_settings(password: str, settings: Settings) -> str:
    return hash_password(
        password,
        time_cost=settings.argon2_time_cost,
        memory_cost_kib=settings.argon2_memory_cost_kib,
        parallelism=settings.argon2_parallelism,
    )


def _validate_policy_or_400(password: str, *, email: str, settings: Settings) -> None:
    try:
        validate_password_policy(
            password,
            email=email,
            min_length=settings.password_min_length,
            max_length=settings.password_max_length,
        )
    except ValueError as exc:
        raise BadRequestError(str(exc), code="weak_password") from exc


def _resolve_role_entities(db: Session, role_codes: Iterable[StaffRole]) -> list[Role]:
    unique_codes = sorted({code.value for code in role_codes})
    roles = list(db.scalars(select(Role).where(Role.code.in_(unique_codes))).all())
    found_codes = {r.code for r in roles}
    missing = set(unique_codes) - found_codes
    if missing:
        raise NotFoundError(f"Unknown RBAC role(s): {', '.join(sorted(missing))}.")
    return roles


def _revoke_all_user_sessions(
    db: Session,
    *,
    user_id: uuid.UUID,
    revoked_by_id: uuid.UUID | None,
    reason: str,
) -> int:
    now = utc_now()
    result = db.execute(
        update(StaffSession)
        .where(
            StaffSession.staff_user_id == user_id,
            StaffSession.revoked_at.is_(None),
        )
        .values(revoked_at=now, revoked_by_id=revoked_by_id, revocation_reason=reason)
    )
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0


def _lock_admin_role(db: Session) -> uuid.UUID | None:
    """Serialize changes to staff activation and role assignments before reading state."""
    return db.scalar(select(Role.id).where(Role.code == StaffRole.ADMIN.value).with_for_update())


def _ensure_not_removing_last_active_admin(
    db: Session, *, admin_role_id: uuid.UUID | None, target_user_id: uuid.UUID
) -> None:
    """Check the active administrators after acquiring the admin role lock."""
    if admin_role_id is None:
        return
    active_admin_ids = list(
        db.scalars(
            select(StaffUser.id)
            .join(StaffRoleAssignment, StaffRoleAssignment.staff_user_id == StaffUser.id)
            .where(
                StaffRoleAssignment.role_id == admin_role_id,
                StaffUser.is_active.is_(True),
            )
        ).all()
    )
    remaining = [uid for uid in active_admin_ids if uid != target_user_id]
    if target_user_id in active_admin_ids and not remaining:
        raise ConflictError(
            "Cannot remove, deactivate, or demote the last active administrator.",
            code="last_admin_protected",
        )


def _ensure_no_self_privilege_change(
    *, actor: AuthenticatedActor, target_user_id: uuid.UUID
) -> None:
    if actor.user_id == target_user_id:
        raise ForbiddenError(
            "You cannot modify your own roles, permissions, or account status.",
            code="self_privilege_modification_forbidden",
        )


def _ensure_can_assign_roles(
    *,
    actor: AuthenticatedActor,
    target_roles: Iterable[StaffRole],
) -> None:
    role_set = set(target_roles)
    if StaffRole.ADMIN in role_set and not actor.has_permission(Permission.ROLES_MANAGE):
        raise ForbiddenError(
            "Permission 'roles.manage' is required to assign the admin role.",
            code="privilege_escalation_denied",
        )


def _sync_staff_roles(
    db: Session,
    *,
    user: StaffUser,
    roles: list[Role],
    assigned_by_id: uuid.UUID | None,
) -> None:
    now = utc_now()
    db.execute(delete(StaffRoleAssignment).where(StaffRoleAssignment.staff_user_id == user.id))
    for role in roles:
        db.add(
            StaffRoleAssignment(
                staff_user_id=user.id,
                role_id=role.id,
                assigned_by_id=assigned_by_id,
                assigned_at=now,
            )
        )
    # Keep legacy primary role column synchronized (prefer highest privilege).
    role_codes = {r.code for r in roles}
    if StaffRole.ADMIN.value in role_codes:
        user.role = StaffRole.ADMIN
    elif StaffRole.MANAGER.value in role_codes:
        user.role = StaffRole.MANAGER
    elif roles:
        user.role = StaffRole(roles[0].code)


def authenticate_staff(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    client_ip: str | None = None,
) -> LoginResponse:
    """Authenticate staff with Argon2id, auto-rehash, throttling, and generic errors."""
    normalized_email = email.strip().lower()
    check_login_not_throttled(db, email=normalized_email, client_ip=client_ip)

    stmt = (
        select(StaffUser)
        .options(*_staff_load_options())  # type: ignore[arg-type]
        .where(StaffUser.email == normalized_email)
    )
    user = db.scalar(stmt)

    if user is None:
        verify_dummy_password(password)
        failed_count, throttled_until = record_failed_login_attempt(
            db, email=normalized_email, client_ip=client_ip, settings=settings
        )
        event = "auth.login_throttled" if throttled_until else "auth.login_failed"
        record_audit(
            db,
            actor_id=None,
            action=event,
            target_type="staff_user",
            target_id=hash_identifier(normalized_email)[:16],
            new_values={"reason": "invalid_credentials", "failed_count": failed_count},
        )
        db.commit()
        logger.warning(
            "login_failed",
            extra={
                "event": event,
                "failed_count": failed_count,
                "throttled": throttled_until is not None,
            },
        )
        raise UnauthorizedError(_GENERIC_LOGIN_ERROR, code="invalid_credentials")

    is_valid, needs_rehash = verify_and_check_rehash(
        password,
        user.password_hash,
        time_cost=settings.argon2_time_cost,
        memory_cost_kib=settings.argon2_memory_cost_kib,
        parallelism=settings.argon2_parallelism,
    )
    if not is_valid or not user.is_active:
        failed_count, throttled_until = record_failed_login_attempt(
            db, email=normalized_email, client_ip=client_ip, settings=settings
        )
        event = "auth.login_throttled" if throttled_until else "auth.login_failed"
        reason = "account_disabled" if (is_valid and not user.is_active) else "invalid_credentials"
        record_audit(
            db,
            actor_id=user.id,
            action=event,
            target_type="staff_user",
            target_id=user.id,
            new_values={"reason": reason, "failed_count": failed_count},
        )
        db.commit()
        logger.warning(
            "login_failed",
            extra={
                "event": event,
                "failed_count": failed_count,
                "throttled": throttled_until is not None,
            },
        )
        # Identical generic error prevents account enumeration & disabled-state probing.
        raise UnauthorizedError(_GENERIC_LOGIN_ERROR, code="invalid_credentials")

    now = utc_now()
    if needs_rehash:
        user.password_hash = _hash_with_settings(password, settings)

    clear_login_attempts(db, email=normalized_email, client_ip=client_ip)
    expires_at = now + timedelta(minutes=settings.session_ttl_minutes)
    raw_token = generate_opaque_token()
    session = StaffSession(
        staff_user_id=user.id,
        token_hash=hash_opaque_token(raw_token),
        created_at=now,
        expires_at=expires_at,
        last_used_at=now,
    )
    user.last_login_at = now
    db.add(session)
    db.flush()

    record_audit(
        db,
        actor_id=user.id,
        action="auth.login_succeeded",
        target_type="staff_user",
        target_id=user.id,
        new_values={
            "session_id": session.id,
            "expires_at": expires_at,
            "password_rehashed": needs_rehash,
        },
    )
    db.commit()
    return LoginResponse(
        access_token=raw_token,
        expires_at=expires_at,
        user=to_staff_response(get_staff_user(db, user.id)),
    )


def resolve_actor_from_token(db: Session, raw_token: str) -> AuthenticatedActor:
    """Validate an opaque bearer token and load live RBAC permissions from PostgreSQL."""
    token_hash = hash_opaque_token(raw_token)
    now = utc_now()
    result = (
        db.execute(
            select(StaffSession.id, StaffUser)
            .join(StaffUser, StaffUser.id == StaffSession.staff_user_id)
            .options(
                selectinload(StaffUser.permission_overrides),
                joinedload(StaffUser.role_assignments)
                .joinedload(StaffRoleAssignment.role)
                .joinedload(Role.permission_links)
                .joinedload(RolePermission.permission),
            )
            .where(
                StaffSession.token_hash == token_hash,
                StaffSession.revoked_at.is_(None),
                StaffSession.expires_at > now,
                StaffUser.is_active.is_(True),
            )
        )
        .unique()
        .one_or_none()
    )
    if result is None:
        raise UnauthorizedError("Invalid or expired session token.", code="invalid_session")

    session_id, user = result
    return AuthenticatedActor(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        roles=_get_assigned_roles(user),
        permissions=get_effective_permissions(user),
        session_id=session_id,
    )


def revoke_session(db: Session, *, actor: AuthenticatedActor) -> None:
    """Revoke the caller's active session (logout)."""
    now = utc_now()
    session = db.get(StaffSession, actor.session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = now
        session.revoked_by_id = actor.user_id
        session.revocation_reason = "logout"
        record_audit(
            db,
            actor_id=actor.user_id,
            action="auth.logout",
            target_type="staff_session",
            target_id=session.id,
            new_values={"revoked_at": now},
        )
        db.commit()


def change_own_password(
    db: Session,
    *,
    actor: AuthenticatedActor,
    current_password: str,
    new_password: str,
    settings: Settings,
) -> int:
    """Verify current password, re-hash with Argon2id, and revoke all active sessions."""
    user = get_staff_user(db, actor.user_id)
    valid, _ = verify_and_check_rehash(
        current_password,
        user.password_hash,
        time_cost=settings.argon2_time_cost,
        memory_cost_kib=settings.argon2_memory_cost_kib,
        parallelism=settings.argon2_parallelism,
    )
    if not valid:
        raise UnauthorizedError("Current password is incorrect.", code="invalid_credentials")
    _validate_policy_or_400(new_password, email=user.email, settings=settings)

    now = utc_now()
    user.password_hash = _hash_with_settings(new_password, settings)
    user.password_changed_at = now
    revoked_count = _revoke_all_user_sessions(
        db, user_id=user.id, revoked_by_id=actor.user_id, reason="password_changed"
    )
    record_audit(
        db,
        actor_id=actor.user_id,
        action="auth.password_changed",
        target_type="staff_user",
        target_id=user.id,
        new_values={"password_changed_at": now, "sessions_revoked": revoked_count},
    )
    db.commit()
    return revoked_count


def reset_staff_password(
    db: Session,
    *,
    user_id: uuid.UUID,
    new_password: str,
    actor: AuthenticatedActor,
    settings: Settings,
) -> int:
    """Admin-controlled password reset invalidating all target user sessions."""
    user = get_staff_user(db, user_id)
    if user.role == StaffRole.ADMIN and not actor.has_permission(Permission.ROLES_MANAGE):
        raise ForbiddenError(
            "Permission 'roles.manage' is required to reset an administrator password.",
            code="privilege_escalation_denied",
        )
    _validate_policy_or_400(new_password, email=user.email, settings=settings)

    now = utc_now()
    user.password_hash = _hash_with_settings(new_password, settings)
    user.password_changed_at = now
    revoked_count = _revoke_all_user_sessions(
        db, user_id=user.id, revoked_by_id=actor.user_id, reason="admin_password_reset"
    )
    record_audit(
        db,
        actor_id=actor.user_id,
        action="auth.password_reset",
        target_type="staff_user",
        target_id=user.id,
        new_values={"password_changed_at": now, "sessions_revoked": revoked_count},
    )
    db.commit()
    return revoked_count


def revoke_staff_sessions(
    db: Session,
    *,
    user_id: uuid.UUID,
    actor: AuthenticatedActor,
) -> int:
    """Administratively revoke all active sessions for a staff account."""
    user = get_staff_user(db, user_id)
    revoked_count = _revoke_all_user_sessions(
        db, user_id=user.id, revoked_by_id=actor.user_id, reason="admin_revoked"
    )
    record_audit(
        db,
        actor_id=actor.user_id,
        action="auth.sessions_revoked",
        target_type="staff_user",
        target_id=user.id,
        new_values={"sessions_revoked": revoked_count},
    )
    db.commit()
    return revoked_count


def cleanup_expired_sessions(db: Session) -> int:
    """Delete sessions whose expiration timestamp is in the past."""
    now = utc_now()
    result = db.execute(delete(StaffSession).where(StaffSession.expires_at < now))
    db.commit()
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0


def create_staff_user(
    db: Session,
    *,
    payload: StaffUserCreate,
    actor: AuthenticatedActor,
    settings: Settings,
) -> StaffUser:
    """Create a staff account with Argon2id password, RBAC roles, and audit record."""
    requested_roles = payload.roles if payload.roles else [payload.role]
    _ensure_can_assign_roles(actor=actor, target_roles=requested_roles)
    _validate_policy_or_400(payload.password, email=payload.email, settings=settings)

    existing = db.scalar(select(StaffUser.id).where(StaffUser.email == payload.email))
    if existing is not None:
        raise ConflictError("A staff account with this email already exists.")

    role_entities = _resolve_role_entities(db, requested_roles)
    now = utc_now()
    user = StaffUser(
        email=payload.email,
        full_name=payload.full_name.strip(),
        password_hash=_hash_with_settings(payload.password, settings),
        role=requested_roles[0],
        is_active=True,
        password_changed_at=now,
    )
    db.add(user)
    db.flush()
    _sync_staff_roles(db, user=user, roles=role_entities, assigned_by_id=actor.user_id)
    db.flush()

    record_audit(
        db,
        actor_id=actor.user_id,
        action="staff.created",
        target_type="staff_user",
        target_id=user.id,
        new_values={
            "email": user.email,
            "full_name": user.full_name,
            "roles": sorted(r.code for r in role_entities),
            "is_active": user.is_active,
        },
    )
    db.commit()
    return get_staff_user(db, user.id)


def get_staff_user(db: Session, user_id: uuid.UUID) -> StaffUser:
    """Fetch a staff user with live RBAC roles and permission overrides."""
    user: StaffUser | None = db.scalar(
        select(StaffUser)
        .options(*_staff_load_options())  # type: ignore[arg-type]
        .where(StaffUser.id == user_id)
    )
    if user is None:
        raise NotFoundError("Staff account not found.")
    return user


def list_staff_users(
    db: Session,
    *,
    is_active: bool | None = None,
    role: StaffRole | None = None,
    query: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[StaffUser], int]:
    """List staff accounts with optional active, role, and text filters."""
    stmt = select(StaffUser).options(*_staff_load_options())  # type: ignore[arg-type]
    count_stmt = select(func.count(StaffUser.id))
    if is_active is not None:
        stmt = stmt.where(StaffUser.is_active.is_(is_active))
        count_stmt = count_stmt.where(StaffUser.is_active.is_(is_active))
    if role is not None:
        stmt = stmt.where(StaffUser.role == role)
        count_stmt = count_stmt.where(StaffUser.role == role)
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        predicate = StaffUser.full_name.ilike(pattern) | StaffUser.email.ilike(pattern)
        stmt = stmt.where(predicate)
        count_stmt = count_stmt.where(predicate)
    total = db.scalar(count_stmt) or 0
    items = list(db.scalars(stmt.order_by(StaffUser.full_name.asc()).offset(offset).limit(limit)))
    return items, total


def update_staff_user(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: StaffUserUpdate,
    actor: AuthenticatedActor,
) -> StaffUser:
    """Update profile, role, or status with self-modification & last-admin guards."""
    if payload.role is not None and not actor.has_permission(Permission.ROLES_MANAGE):
        raise ForbiddenError("Permission 'roles.manage' is required to change staff roles.")
    if payload.is_active is not None:
        required = Permission.STAFF_ACTIVATE if payload.is_active else Permission.STAFF_DEACTIVATE
        if not actor.has_permission(required):
            raise ForbiddenError(
                f"Permission '{required.value}' is required to change staff status."
            )
    admin_role_id = (
        _lock_admin_role(db) if payload.role is not None or payload.is_active is not None else None
    )
    user = get_staff_user(db, user_id)
    if payload.role is not None or payload.is_active is not None:
        _ensure_no_self_privilege_change(actor=actor, target_user_id=user.id)

    old_values = {
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
    }
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.role is not None:
        _ensure_can_assign_roles(actor=actor, target_roles=[payload.role])
        if payload.role != StaffRole.ADMIN and StaffRole.ADMIN in _get_assigned_roles(user):
            _ensure_not_removing_last_active_admin(
                db, admin_role_id=admin_role_id, target_user_id=user.id
            )
        role_entities = _resolve_role_entities(db, [payload.role])
        _sync_staff_roles(db, user=user, roles=role_entities, assigned_by_id=actor.user_id)
    if payload.is_active is not None:
        if not payload.is_active:
            _ensure_not_removing_last_active_admin(
                db, admin_role_id=admin_role_id, target_user_id=user.id
            )
            user.is_active = False
            user.deactivated_at = utc_now()
            user.deactivated_by_id = actor.user_id
            _revoke_all_user_sessions(
                db, user_id=user.id, revoked_by_id=actor.user_id, reason="account_deactivated"
            )
        else:
            user.is_active = True
            user.deactivated_at = None
            user.deactivated_by_id = None

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="staff.updated",
        target_type="staff_user",
        target_id=user.id,
        old_values=old_values,
        new_values={
            "full_name": user.full_name,
            "role": user.role,
            "is_active": user.is_active,
        },
    )
    db.commit()
    return get_staff_user(db, user.id)


def activate_staff_user(
    db: Session,
    *,
    user_id: uuid.UUID,
    actor: AuthenticatedActor,
) -> StaffUser:
    _lock_admin_role(db)
    user = get_staff_user(db, user_id)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user.id)
    old_active = user.is_active
    user.is_active = True
    user.deactivated_at = None
    user.deactivated_by_id = None
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="staff.activated",
        target_type="staff_user",
        target_id=user.id,
        old_values={"is_active": old_active},
        new_values={"is_active": True},
    )
    db.commit()
    return get_staff_user(db, user.id)


def deactivate_staff_user(
    db: Session,
    *,
    user_id: uuid.UUID,
    actor: AuthenticatedActor,
) -> StaffUser:
    admin_role_id = _lock_admin_role(db)
    user = get_staff_user(db, user_id)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user.id)
    _ensure_not_removing_last_active_admin(db, admin_role_id=admin_role_id, target_user_id=user.id)
    now = utc_now()
    old_active = user.is_active
    user.is_active = False
    user.deactivated_at = now
    user.deactivated_by_id = actor.user_id
    revoked_count = _revoke_all_user_sessions(
        db, user_id=user.id, revoked_by_id=actor.user_id, reason="account_deactivated"
    )
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="staff.deactivated",
        target_type="staff_user",
        target_id=user.id,
        old_values={"is_active": old_active},
        new_values={"is_active": False, "sessions_revoked": revoked_count},
    )
    db.commit()
    return get_staff_user(db, user.id)


def assign_staff_roles(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: AssignRolesRequest,
    actor: AuthenticatedActor,
) -> StaffUser:
    """Replace assigned roles on a staff user with escalation & last-admin guards."""
    admin_role_id = _lock_admin_role(db)
    user = get_staff_user(db, user_id)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user.id)
    old_roles = sorted(r.value for r in _get_assigned_roles(user))
    new_role_set = set(payload.roles)
    if StaffRole.ADMIN in _get_assigned_roles(user) and StaffRole.ADMIN not in new_role_set:
        _ensure_not_removing_last_active_admin(
            db, admin_role_id=admin_role_id, target_user_id=user.id
        )

    role_entities = _resolve_role_entities(db, new_role_set)
    _sync_staff_roles(db, user=user, roles=role_entities, assigned_by_id=actor.user_id)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="rbac.staff_roles_updated",
        target_type="staff_user",
        target_id=user.id,
        old_values={"roles": old_roles},
        new_values={"roles": sorted(r.code for r in role_entities)},
    )
    db.commit()
    return get_staff_user(db, user.id)


def set_permission_override(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: PermissionOverrideRequest,
    actor: AuthenticatedActor,
) -> StaffUser:
    """Upsert an explicit per-user allow/deny permission override."""
    user = get_staff_user(db, user_id)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user.id)
    existing = next(
        (ov for ov in user.permission_overrides if ov.permission == payload.permission.value),
        None,
    )
    old_effect = existing.effect if existing is not None else None
    if existing is None:
        existing = StaffPermissionOverride(
            staff_user_id=user.id,
            permission=payload.permission.value,
            effect=payload.effect,
            updated_by_id=actor.user_id,
        )
        db.add(existing)
    else:
        existing.effect = payload.effect
        existing.updated_by_id = actor.user_id
    db.flush()

    record_audit(
        db,
        actor_id=actor.user_id,
        action="rbac.permission_override_set",
        target_type="staff_user",
        target_id=user.id,
        old_values={"permission": payload.permission.value, "effect": old_effect},
        new_values={"permission": payload.permission.value, "effect": payload.effect},
    )
    db.commit()
    return get_staff_user(db, user.id)


def list_roles(db: Session) -> list[RoleResponse]:
    roles = list(
        db.scalars(
            select(Role)
            .options(selectinload(Role.permission_links).selectinload(RolePermission.permission))
            .order_by(Role.code.asc())
        ).all()
    )
    return [
        RoleResponse(
            id=role.id,
            code=role.code,
            name=role.name,
            description=role.description,
            is_system=role.is_system,
            permissions=sorted(link.permission.code for link in role.permission_links),
        )
        for role in roles
    ]


def list_permissions(db: Session) -> list[PermissionResponse]:
    perms = list(db.scalars(select(PermissionRecord).order_by(PermissionRecord.code.asc())).all())
    return [PermissionResponse.model_validate(p) for p in perms]


def update_role_permissions(
    db: Session,
    *,
    role_code: str,
    payload: RolePermissionsUpdateRequest,
    actor: AuthenticatedActor,
) -> RoleResponse:
    """Replace permissions assigned to an RBAC role (prevents admin lockout)."""
    normalized = role_code.strip().lower()
    role = db.scalar(
        select(Role)
        .options(selectinload(Role.permission_links).selectinload(RolePermission.permission))
        .where(Role.code == normalized)
    )
    if role is None:
        raise NotFoundError(f"Role {normalized!r} not found.")

    desired_codes = {p.value for p in payload.permissions}
    if role.code == StaffRole.ADMIN.value and Permission.ROLES_MANAGE.value not in desired_codes:
        raise ConflictError(
            "Cannot remove 'roles.manage' from the admin role to prevent administrative lockout.",
            code="admin_lockout_prevented",
        )

    old_codes = sorted(link.permission.code for link in role.permission_links)
    perm_entities = list(
        db.scalars(select(PermissionRecord).where(PermissionRecord.code.in_(desired_codes))).all()
    )
    now = utc_now()
    db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for perm_entity in perm_entities:
        db.add(RolePermission(role_id=role.id, permission_id=perm_entity.id, created_at=now))
    db.flush()

    new_codes = sorted(p.code for p in perm_entities)
    record_audit(
        db,
        actor_id=actor.user_id,
        action="rbac.role_permissions_updated",
        target_type="role",
        target_id=role.id,
        old_values={"role": role.code, "permissions": old_codes},
        new_values={"role": role.code, "permissions": new_codes},
    )
    db.commit()
    return RoleResponse(
        id=role.id,
        code=role.code,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permissions=new_codes,
    )
