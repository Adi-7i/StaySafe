"""Business logic for Argon2id auth, RBAC, sessions, and staff management."""

import logging
import uuid
from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import ColumnElement, CursorResult, and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Load, Session, defer, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import unit_of_work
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
    verify_password,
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
from stayeasy.modules.accounts.permissions import (
    PROVISIONAL_ROLE_PERMISSIONS,
    Permission,
    compute_effective_permissions,
)
from stayeasy.modules.accounts.schemas import (
    AssignRolesRequest,
    AuthenticatedActor,
    LoginResponse,
    PermissionOverrideRequest,
    PermissionResponse,
    RolePermissionsUpdateRequest,
    RoleResponse,
    StaffAccountResponse,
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
_STAFF_ROLES = frozenset({StaffRole.MANAGER, StaffRole.RECEPTIONIST})


def _staff_load_options(*, include_permissions: bool) -> tuple[Load, ...]:
    roles = (
        Load(StaffUser)
        .selectinload(StaffUser.role_assignments)
        .joinedload(StaffRoleAssignment.role)
    )
    if include_permissions:
        roles = roles.selectinload(Role.permission_links).joinedload(RolePermission.permission)
    return Load(StaffUser).selectinload(StaffUser.permission_overrides), roles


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


def to_staff_response(
    user: StaffUser,
    *,
    roles: Iterable[StaffRole] | None = None,
    permissions: Iterable[Permission] | None = None,
) -> StaffUserResponse:
    """Serialize a StaffUser ORM instance without ever exposing password_hash."""
    return StaffUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        roles=sorted(_get_assigned_roles(user) if roles is None else roles),
        is_active=user.is_active,
        last_login_at=user.last_login_at,
        password_changed_at=user.password_changed_at,
        deactivated_at=user.deactivated_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        effective_permissions=sorted(
            get_effective_permissions(user) if permissions is None else permissions
        ),
    )


def to_staff_account_response(
    user: StaffUser, *, roles: Iterable[StaffRole] | None = None
) -> StaffAccountResponse:
    return StaffAccountResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        roles=sorted(_get_assigned_roles(user) if roles is None else roles),
        is_active=_active_account(user),
        created_at=user.created_at,
        updated_at=user.updated_at,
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
            max_length=min(settings.password_max_length, 256),
        )
    except ValueError as exc:
        raise BadRequestError(str(exc), code="weak_password") from exc


def _resolve_role_entities(
    db: Session, role_codes: Iterable[StaffRole], *, include_permissions: bool = False
) -> list[Role]:
    unique_codes = sorted({code.value for code in role_codes})
    statement = select(Role).where(Role.code.in_(unique_codes), Role.is_system.is_(True))
    if include_permissions:
        statement = statement.options(
            selectinload(Role.permission_links).joinedload(RolePermission.permission)
        )
    roles = list(db.scalars(statement).all())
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


def _active_account(user: StaffUser) -> bool:
    return user.is_active and user.deactivated_at is None


def _require_live_session(db: Session, actor: AuthenticatedActor) -> None:
    session = db.scalar(
        select(StaffSession.id).where(
            StaffSession.id == actor.session_id,
            StaffSession.staff_user_id == actor.user_id,
            StaffSession.revoked_at.is_(None),
            StaffSession.expires_at > utc_now(),
        )
    )
    if session is None:
        raise UnauthorizedError("Invalid or expired session token.", code="invalid_session")


def _rotate_credential(
    db: Session,
    user: StaffUser,
    *,
    password: str,
    settings: Settings,
    actor_id: uuid.UUID | None,
    reason: str,
) -> int:
    """Replace the credential and revoke sessions while holding the account lock."""
    _validate_policy_or_400(password, email=user.email, settings=settings)
    if verify_password(password, user.password_hash):
        raise BadRequestError(
            "Choose a password different from the current password.", code="password_unchanged"
        )
    user.password_hash = _hash_with_settings(password, settings)
    user.password_changed_at = utc_now()
    return _revoke_all_user_sessions(db, user_id=user.id, revoked_by_id=actor_id, reason=reason)


def _administrator_account() -> ColumnElement[bool]:
    """Recognize the legacy primary role and normalized role assignments."""
    assigned = (
        select(StaffRoleAssignment.staff_user_id)
        .join(Role, Role.id == StaffRoleAssignment.role_id)
        .where(StaffRoleAssignment.staff_user_id == StaffUser.id, Role.code == StaffRole.ADMIN)
        .exists()
    )
    return or_(StaffUser.role == StaffRole.ADMIN, assigned)


def _ensure_no_self_privilege_change(
    *, actor: AuthenticatedActor, target_user_id: uuid.UUID
) -> None:
    if actor.user_id == target_user_id:
        raise ForbiddenError(
            "You cannot modify your own roles, permissions, or account status.",
            code="self_privilege_modification_forbidden",
        )


def _require_account_administrator(actor: AuthenticatedActor, permission: Permission) -> None:
    if not actor.has_role(StaffRole.ADMIN):
        raise ForbiddenError(
            "Only an administrator can perform this staff provisioning or RBAC action.",
            code="administrator_role_required",
        )
    if not actor.has_permission(permission):
        raise ForbiddenError("You do not have permission to manage this account.")


def _require_staff_roles(target_roles: Iterable[StaffRole]) -> None:
    if not _STAFF_ROLES.issuperset(target_roles):
        raise ForbiddenError(
            "The administrator role is reserved for terminal provisioning.",
            code="admin_role_reserved",
        )


def _is_administrator(user: StaffUser) -> bool:
    return user.role == StaffRole.ADMIN or StaffRole.ADMIN in _get_assigned_roles(user)


def _require_non_admin_target(user: StaffUser) -> None:
    if _is_administrator(user):
        raise ForbiddenError(
            "Administrator accounts are protected from this staff operation.",
            code="admin_account_protected",
        )
    _require_staff_roles(_get_assigned_roles(user))


def _approved_role_permissions(roles: Iterable[StaffRole]) -> set[Permission]:
    return set().union(*(PROVISIONAL_ROLE_PERMISSIONS[role] for role in roles))


def _role_permission_codes(roles: Iterable[Role]) -> set[str]:
    return {link.permission.code for role in roles for link in role.permission_links}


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


def _create_staff_identity(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    settings: Settings,
    roles: list[Role],
    assigned_by_id: uuid.UUID | None,
) -> StaffUser:
    """Persist credentials and role links inside the caller's transaction."""
    user = StaffUser(
        email=email,
        full_name=full_name.strip(),
        password_hash=_hash_with_settings(password, settings),
        role=StaffRole(roles[0].code),
        is_active=True,
        password_changed_at=utc_now(),
    )
    db.add(user)
    db.flush()
    _sync_staff_roles(db, user=user, roles=roles, assigned_by_id=assigned_by_id)
    db.flush()
    return user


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

    matches = db.scalars(
        select(StaffUser)
        .where(func.lower(func.btrim(StaffUser.email)) == normalized_email)
        .limit(2)
    ).all()
    user = matches[0] if len(matches) == 1 else None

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

    verified_hash = user.password_hash
    verified_at = user.password_changed_at
    is_valid, needs_rehash = verify_and_check_rehash(
        password,
        verified_hash,
        time_cost=settings.argon2_time_cost,
        memory_cost_kib=settings.argon2_memory_cost_kib,
        parallelism=settings.argon2_parallelism,
    )
    if is_valid and _active_account(user):
        # A password check can overlap recovery or deactivation. Only issue a session
        # after the current account row is locked and still matches the verified hash.
        user = get_staff_user(db, user.id, lock=True)
        is_valid = user.email.strip().lower() == normalized_email
        if is_valid and user.password_hash != verified_hash:
            # A simultaneous successful login can rehash the same credential.
            is_valid = user.password_changed_at == verified_at and verify_password(
                password, user.password_hash
            )
            needs_rehash = False
    if not is_valid or not _active_account(user):
        failed_count, throttled_until = record_failed_login_attempt(
            db, email=normalized_email, client_ip=client_ip, settings=settings
        )
        event = "auth.login_throttled" if throttled_until else "auth.login_failed"
        reason = "account_disabled" if is_valid else "invalid_credentials"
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
    response = LoginResponse(
        access_token=raw_token,
        expires_at=expires_at,
        user=to_staff_response(user),
    )
    db.commit()
    return response


def resolve_session_account(db: Session, raw_token: str) -> tuple[uuid.UUID, StaffUserResponse]:
    """Validate an opaque session and load the active account and its live grants."""
    role_codes = (
        select(func.array_agg(Role.code))
        .select_from(StaffRoleAssignment)
        .join(Role, Role.id == StaffRoleAssignment.role_id)
        .where(StaffRoleAssignment.staff_user_id == StaffUser.id)
        .scalar_subquery()
    )
    permission_codes = (
        select(func.array_agg(PermissionRecord.code.distinct()))
        .select_from(StaffRoleAssignment)
        .join(RolePermission, RolePermission.role_id == StaffRoleAssignment.role_id)
        .join(PermissionRecord, PermissionRecord.id == RolePermission.permission_id)
        .where(StaffRoleAssignment.staff_user_id == StaffUser.id)
        .scalar_subquery()
    )
    overrides = (
        select(
            func.jsonb_object_agg(
                StaffPermissionOverride.permission, StaffPermissionOverride.effect
            )
        )
        .where(StaffPermissionOverride.staff_user_id == StaffUser.id)
        .scalar_subquery()
    )
    # Return one account row with compact grants, while keeping session validation and
    # permission resolution in the same PostgreSQL statement snapshot.
    result = db.execute(
        select(StaffSession.id, StaffUser, role_codes, permission_codes, overrides)
        .join(StaffUser, StaffUser.id == StaffSession.staff_user_id)
        .options(defer(StaffUser.password_hash, raiseload=True))
        .where(
            StaffSession.token_hash == hash_opaque_token(raw_token),
            StaffSession.revoked_at.is_(None),
            StaffSession.expires_at > utc_now(),
            StaffUser.is_active.is_(True),
            StaffUser.deactivated_at.is_(None),
        )
    ).one_or_none()
    if result is None:
        raise UnauthorizedError("Invalid or expired session token.", code="invalid_session")

    session_id, user, assigned_codes, allowed_codes, override_effects = result
    assigned = set(assigned_codes or ())
    allowed = set(allowed_codes or ())
    effects = override_effects or {}
    roles = {role for role in StaffRole if role.value in assigned} or {user.role}
    permissions = compute_effective_permissions(
        user.role if not assigned else None,
        role_permissions=(permission for permission in Permission if permission.value in allowed),
        granted=(
            permission for permission in Permission if effects.get(permission.value) == "allow"
        ),
        denied=(permission for permission in Permission if effects.get(permission.value) == "deny"),
    )
    return session_id, to_staff_response(user, roles=roles, permissions=permissions)


def resolve_actor_from_token(db: Session, raw_token: str) -> AuthenticatedActor:
    """Build the authorization actor from the active session and account."""
    session_id, profile = resolve_session_account(db, raw_token)
    return AuthenticatedActor(
        user_id=profile.id,
        email=profile.email,
        full_name=profile.full_name,
        role=profile.role,
        roles=frozenset(profile.roles),
        permissions=frozenset(profile.effective_permissions),
        session_id=session_id,
    )


def revoke_session(db: Session, *, actor: AuthenticatedActor) -> None:
    """Revoke the caller's active session (logout)."""
    now = utc_now()
    with unit_of_work(db):
        session_id = db.scalar(
            update(StaffSession)
            .where(
                StaffSession.id == actor.session_id,
                StaffSession.staff_user_id == actor.user_id,
                StaffSession.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoked_by_id=actor.user_id, revocation_reason="logout")
            .returning(StaffSession.id)
        )
        if session_id is not None:
            record_audit(
                db,
                actor_id=actor.user_id,
                action="auth.logout",
                target_type="staff_session",
                target_id=session_id,
                new_values={"source": "staff_api", "revoked_at": now},
            )


def change_own_password(
    db: Session,
    *,
    actor: AuthenticatedActor,
    current_password: str,
    new_password: str,
    settings: Settings,
) -> int:
    """Verify current password, re-hash with Argon2id, and revoke all active sessions."""
    with unit_of_work(db):
        user = get_staff_user(db, actor.user_id, lock=True)
        if not _active_account(user):
            raise UnauthorizedError("Invalid or expired session token.", code="invalid_session")
        _require_live_session(db, actor)
        valid, _ = verify_and_check_rehash(
            current_password,
            user.password_hash,
            time_cost=settings.argon2_time_cost,
            memory_cost_kib=settings.argon2_memory_cost_kib,
            parallelism=settings.argon2_parallelism,
        )
        if not valid:
            raise UnauthorizedError("Current password is incorrect.", code="invalid_credentials")
        revoked_count = _rotate_credential(
            db,
            user,
            password=new_password,
            settings=settings,
            actor_id=actor.user_id,
            reason="password_changed",
        )
        record_audit(
            db,
            actor_id=actor.user_id,
            action="auth.password_changed",
            target_type="staff_user",
            target_id=user.id,
            new_values={
                "source": "staff_api",
                "changed_at": user.password_changed_at,
                "sessions_revoked": revoked_count,
            },
        )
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
    _require_account_administrator(actor, Permission.STAFF_RESET_PASSWORD)
    with unit_of_work(db):
        user = get_staff_user(db, user_id, lock=True)
        _require_non_admin_target(user)
        revoked = _rotate_credential(
            db,
            user,
            password=new_password,
            settings=settings,
            actor_id=actor.user_id,
            reason="admin_password_reset",
        )
        record_audit(
            db,
            actor_id=actor.user_id,
            action="auth.password_reset",
            target_type="staff_user",
            target_id=user.id,
            new_values={
                "source": "staff_api",
                "role": user.role,
                "is_active": _active_account(user),
                "changed_at": user.password_changed_at,
                "sessions_revoked": revoked,
            },
        )
    return revoked


def revoke_staff_sessions(
    db: Session,
    *,
    user_id: uuid.UUID,
    actor: AuthenticatedActor,
) -> int:
    """Administratively revoke all active sessions for a staff account."""
    _require_account_administrator(actor, Permission.STAFF_REVOKE_SESSIONS)
    with unit_of_work(db):
        user = get_staff_user(db, user_id, lock=True)
        if user.id != actor.user_id:
            _require_non_admin_target(user)
        revoked = _revoke_all_user_sessions(
            db, user_id=user.id, revoked_by_id=actor.user_id, reason="admin_revoked"
        )
        record_audit(
            db,
            actor_id=actor.user_id,
            action="auth.sessions_revoked",
            target_type="staff_user",
            target_id=user.id,
            new_values={"source": "staff_api", "sessions_revoked": revoked},
        )
    return revoked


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
) -> StaffAccountResponse:
    """Create a staff account with Argon2id password, RBAC roles, and audit record."""
    _require_account_administrator(actor, Permission.STAFF_CREATE)
    requested_roles = payload.roles or [payload.role]
    _require_staff_roles([payload.role, *requested_roles])
    if "role" in payload.model_fields_set and payload.role not in requested_roles:
        raise BadRequestError("The primary role must be included in the requested roles.")
    _validate_policy_or_400(payload.password, email=payload.email, settings=settings)

    try:
        with unit_of_work(db):
            existing = db.scalar(
                select(StaffUser.id)
                .where(func.lower(func.btrim(StaffUser.email)) == payload.email)
                .limit(1)
            )
            if existing is not None:
                raise ConflictError(
                    "A staff account with this email already exists.", code="duplicate_email"
                )
            roles = _resolve_role_entities(db, requested_roles)
            user = _create_staff_identity(
                db,
                email=payload.email,
                full_name=payload.full_name,
                password=payload.password,
                settings=settings,
                roles=roles,
                assigned_by_id=actor.user_id,
            )
            record_audit(
                db,
                actor_id=actor.user_id,
                action="staff.created",
                target_type="staff_user",
                target_id=user.id,
                new_values={
                    "source": "staff_api",
                    "roles": sorted(role.code for role in roles),
                    "is_active": True,
                },
            )
            response = to_staff_account_response(
                user, roles=(StaffRole(role.code) for role in roles)
            )
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            == "uq_staff_users_email"
        ):
            raise ConflictError(
                "A staff account with this email already exists.", code="duplicate_email"
            ) from None
        raise
    return response


def get_staff_user(
    db: Session, user_id: uuid.UUID, *, lock: bool = False, include_permissions: bool = True
) -> StaffUser:
    """Fetch a staff user with live RBAC roles and permission overrides."""
    statement = (
        select(StaffUser)
        .options(*_staff_load_options(include_permissions=include_permissions))
        .where(StaffUser.id == user_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        # Account mutations preserve keys. Allow unrelated foreign-key references
        # while serializing password, session issuance and lifecycle changes.
        statement = statement.with_for_update(key_share=True)
    user = db.scalar(statement)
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
    filters: list[ColumnElement[bool]] = []
    if is_active is not None:
        active = and_(StaffUser.is_active.is_(True), StaffUser.deactivated_at.is_(None))
        filters.append(active if is_active else ~active)
    if role is not None:
        assignments = select(StaffRoleAssignment.role_id).where(
            StaffRoleAssignment.staff_user_id == StaffUser.id
        )
        assigned_role = (
            assignments.join(Role, Role.id == StaffRoleAssignment.role_id)
            .where(Role.code == role)
            .exists()
        )
        filters.append(or_(assigned_role, and_(StaffUser.role == role, ~assignments.exists())))
    if query and (term := query.strip()):
        filters.append(
            or_(
                StaffUser.full_name.icontains(term, autoescape=True),
                StaffUser.email.icontains(term, autoescape=True),
            )
        )
    total = db.scalar(select(func.count(StaffUser.id)).where(*filters)) or 0
    stmt = (
        select(StaffUser)
        .options(selectinload(StaffUser.role_assignments).selectinload(StaffRoleAssignment.role))
        .where(*filters)
    )
    items = list(
        db.scalars(stmt.order_by(StaffUser.full_name, StaffUser.id).offset(offset).limit(limit))
    )
    return items, total


def update_staff_user(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: StaffUserUpdate,
    actor: AuthenticatedActor,
) -> StaffAccountResponse:
    _require_account_administrator(actor, Permission.STAFF_UPDATE)
    with unit_of_work(db):
        user = get_staff_user(db, user_id, lock=True, include_permissions=False)
        if user.full_name != payload.full_name:
            user.full_name = payload.full_name
            record_audit(
                db,
                actor_id=actor.user_id,
                action="staff.updated",
                target_type="staff_user",
                target_id=user.id,
                new_values={"source": "staff_api", "changed_fields": ["full_name"]},
            )
        return to_staff_account_response(user)


def activate_staff_user(
    db: Session, *, user_id: uuid.UUID, actor: AuthenticatedActor
) -> StaffAccountResponse:
    return _set_staff_active(db, user_id=user_id, actor=actor, active=True)


def deactivate_staff_user(
    db: Session, *, user_id: uuid.UUID, actor: AuthenticatedActor
) -> StaffAccountResponse:
    return _set_staff_active(db, user_id=user_id, actor=actor, active=False)


def _set_staff_active(
    db: Session, *, user_id: uuid.UUID, actor: AuthenticatedActor, active: bool
) -> StaffAccountResponse:
    permission = Permission.STAFF_ACTIVATE if active else Permission.STAFF_DEACTIVATE
    _require_account_administrator(actor, permission)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user_id)
    with unit_of_work(db):
        user = get_staff_user(db, user_id, lock=True, include_permissions=False)
        _require_non_admin_target(user)
        previous = _active_account(user)
        # Repair an inconsistent historical active flag when explicitly deactivating it.
        if previous != active or (not active and user.is_active):
            if active:
                _resolve_role_entities(db, _get_assigned_roles(user))
            user.is_active = active
            user.deactivated_at = None if active else utc_now()
            user.deactivated_by_id = None if active else actor.user_id
            revoked = _revoke_all_user_sessions(
                db,
                user_id=user.id,
                revoked_by_id=actor.user_id,
                reason="staff_reactivated" if active else "staff_deactivated",
            )
            record_audit(
                db,
                actor_id=actor.user_id,
                action="staff.activated" if active else "staff.deactivated",
                target_type="staff_user",
                target_id=user.id,
                old_values={"is_active": previous},
                new_values={
                    "source": "staff_api",
                    "is_active": active,
                    "role": user.role,
                    "sessions_revoked": revoked,
                },
            )
        return to_staff_account_response(user)


def assign_staff_roles(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: AssignRolesRequest,
    actor: AuthenticatedActor,
) -> StaffAccountResponse:
    _require_account_administrator(actor, Permission.ROLES_MANAGE)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user_id)
    _require_staff_roles(payload.roles)
    with unit_of_work(db):
        user = get_staff_user(db, user_id, lock=True, include_permissions=False)
        _require_non_admin_target(user)
        old_roles = _get_assigned_roles(user)
        new_roles = set(payload.roles)
        if old_roles != new_roles or not user.role_assignments:
            roles = _resolve_role_entities(db, new_roles, include_permissions=True)
            retained = _role_permission_codes(roles) & {
                permission.value for permission in _approved_role_permissions(new_roles)
            }
            removed = []
            for override in user.permission_overrides:
                if override.effect == "allow" and override.permission not in retained:
                    removed.append(override.permission)
                    db.delete(override)
            _sync_staff_roles(db, user=user, roles=roles, assigned_by_id=actor.user_id)
            revoked = _revoke_all_user_sessions(
                db, user_id=user.id, revoked_by_id=actor.user_id, reason="staff_roles_changed"
            )
            record_audit(
                db,
                actor_id=actor.user_id,
                action="rbac.staff_roles_updated",
                target_type="staff_user",
                target_id=user.id,
                old_values={"roles": sorted(old_roles)},
                new_values={
                    "source": "staff_api",
                    "roles": sorted(new_roles),
                    "is_active": _active_account(user),
                    "sessions_revoked": revoked,
                    "removed_allow_overrides": sorted(removed),
                },
            )
        return to_staff_account_response(user, roles=new_roles)


def set_permission_override(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: PermissionOverrideRequest,
    actor: AuthenticatedActor,
) -> StaffAccountResponse:
    _require_account_administrator(actor, Permission.ROLES_MANAGE)
    _ensure_no_self_privilege_change(actor=actor, target_user_id=user_id)
    with unit_of_work(db):
        user = get_staff_user(db, user_id, lock=True, include_permissions=False)
        _require_non_admin_target(user)
        roles = _get_assigned_roles(user)
        if payload.effect == "allow" and (
            payload.permission not in _approved_role_permissions(roles)
            or payload.permission
            not in _role_permission_codes(
                _resolve_role_entities(db, roles, include_permissions=True)
            )
        ):
            raise ForbiddenError(
                "An allow override requires an approved and configured staff role permission.",
                code="permission_outside_staff_role",
            )
        existing = next(
            (
                override
                for override in user.permission_overrides
                if override.permission == payload.permission
            ),
            None,
        )
        old_effect = existing.effect if existing is not None else None
        if old_effect != payload.effect:
            if existing is None:
                existing = StaffPermissionOverride(
                    staff_user_id=user.id,
                    permission=payload.permission,
                    effect=payload.effect,
                    updated_by_id=actor.user_id,
                )
                db.add(existing)
            else:
                existing.effect = payload.effect
                existing.updated_by_id = actor.user_id
            record_audit(
                db,
                actor_id=actor.user_id,
                action="rbac.permission_override_set",
                target_type="staff_user",
                target_id=user.id,
                old_values={"permission": payload.permission.value, "effect": old_effect},
                new_values={
                    "source": "staff_api",
                    "permission": payload.permission.value,
                    "effect": payload.effect,
                },
            )
        return to_staff_account_response(user)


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
    """Update non-administrator role grants within the canonical staff policy."""
    _require_account_administrator(actor, Permission.ROLES_MANAGE)
    normalized = role_code.strip().lower()
    if normalized == StaffRole.ADMIN:
        raise ForbiddenError(
            "Administrator role permissions are protected.",
            code="admin_role_permissions_protected",
        )
    if normalized not in _STAFF_ROLES:
        raise NotFoundError("Staff role not found.")

    with unit_of_work(db):
        role = db.scalar(
            select(Role)
            .options(selectinload(Role.permission_links).selectinload(RolePermission.permission))
            .where(Role.code == normalized, Role.is_system.is_(True))
            .with_for_update(key_share=True)
        )
        if role is None:
            raise NotFoundError("Staff role not found.")

        old_codes = _role_permission_codes([role])
        desired_codes = {permission.value for permission in payload.permissions}
        approved = {
            permission.value for permission in _approved_role_permissions([StaffRole(normalized)])
        }
        if desired_codes - old_codes - approved:
            raise ForbiddenError(
                "New grants must belong to the approved staff role.",
                code="permission_outside_staff_role",
            )
        new_codes = sorted(desired_codes)
        if desired_codes != old_codes:
            added = desired_codes - old_codes
            permissions = list(
                db.scalars(select(PermissionRecord).where(PermissionRecord.code.in_(added)))
            )
            if len(permissions) != len(added):
                raise NotFoundError("A requested permission is unavailable.")
            for link in role.permission_links:
                if link.permission.code not in desired_codes:
                    db.delete(link)
            now = utc_now()
            for permission in permissions:
                db.add(RolePermission(role_id=role.id, permission_id=permission.id, created_at=now))
            record_audit(
                db,
                actor_id=actor.user_id,
                action="rbac.role_permissions_updated",
                target_type="role",
                target_id=role.id,
                old_values={"role": role.code, "permissions": sorted(old_codes)},
                new_values={"source": "staff_api", "role": role.code, "permissions": new_codes},
            )
        result = RoleResponse(
            id=role.id,
            code=role.code,
            name=role.name,
            description=role.description,
            is_system=role.is_system,
            permissions=new_codes,
        )
    return result
