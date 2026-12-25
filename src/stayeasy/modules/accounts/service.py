"""Business logic for staff accounts, sessions, and permission overrides."""

import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from stayeasy.core.security import (
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    verify_password,
)
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import StaffPermissionOverride, StaffSession, StaffUser
from stayeasy.modules.accounts.permissions import Permission, compute_effective_permissions
from stayeasy.modules.accounts.schemas import (
    AuthenticatedActor,
    LoginResponse,
    PermissionOverrideRequest,
    StaffUserCreate,
    StaffUserResponse,
    StaffUserUpdate,
)
from stayeasy.modules.audit.service import record_audit


def get_effective_permissions(user: StaffUser) -> frozenset[Permission]:
    """Compute effective permissions from a user's role and DB overrides."""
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
    return compute_effective_permissions(user.role, granted=granted, denied=denied)


def to_staff_response(user: StaffUser) -> StaffUserResponse:
    """Serialize a StaffUser ORM instance including computed permissions."""
    perms = sorted(get_effective_permissions(user), key=lambda p: p.value)
    return StaffUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        effective_permissions=perms,
    )


def authenticate_staff(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
) -> LoginResponse:
    """Authenticate a staff user and issue an opaque DB-backed session token."""
    stmt = (
        select(StaffUser)
        .options(selectinload(StaffUser.permission_overrides))
        .where(StaffUser.email == email.strip().lower())
    )
    user = db.scalar(stmt)
    if user is None or not verify_password(password, user.password_hash):
        raise UnauthorizedError("Invalid email or password.", code="invalid_credentials")
    if not user.is_active:
        raise UnauthorizedError("This account is disabled.", code="account_disabled")

    now = utc_now()
    expires_at = now + timedelta(minutes=settings.session_ttl_minutes)
    raw_token = generate_opaque_token()
    session = StaffSession(
        staff_user_id=user.id,
        token_hash=hash_opaque_token(raw_token),
        created_at=now,
        expires_at=expires_at,
    )
    user.last_login_at = now
    db.add(session)
    db.flush()

    record_audit(
        db,
        actor_id=user.id,
        action="staff.login",
        target_type="staff_user",
        target_id=user.id,
        new_values={"session_id": session.id, "expires_at": expires_at},
    )
    db.commit()
    db.refresh(user)
    return LoginResponse(
        access_token=raw_token,
        expires_at=expires_at,
        user=to_staff_response(user),
    )


def resolve_actor_from_token(db: Session, raw_token: str) -> AuthenticatedActor:
    """Validate an opaque bearer token and return the active staff actor."""
    token_hash = hash_opaque_token(raw_token)
    now = utc_now()
    session = db.scalar(
        select(StaffSession).where(
            StaffSession.token_hash == token_hash,
            StaffSession.revoked_at.is_(None),
            StaffSession.expires_at > now,
        )
    )
    if session is None:
        raise UnauthorizedError("Invalid or expired session token.", code="invalid_session")

    user = db.scalar(
        select(StaffUser)
        .options(selectinload(StaffUser.permission_overrides))
        .where(StaffUser.id == session.staff_user_id)
    )
    if user is None or not user.is_active:
        raise UnauthorizedError("Account is disabled or unavailable.", code="account_disabled")

    return AuthenticatedActor(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        permissions=get_effective_permissions(user),
        session_id=session.id,
    )


def revoke_session(db: Session, *, actor: AuthenticatedActor) -> None:
    """Revoke the caller's active session."""
    now = utc_now()
    session = db.get(StaffSession, actor.session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = now
        record_audit(
            db,
            actor_id=actor.user_id,
            action="staff.logout",
            target_type="staff_session",
            target_id=session.id,
            new_values={"revoked_at": now},
        )
        db.commit()


def create_staff_user(
    db: Session,
    *,
    payload: StaffUserCreate,
    actor: AuthenticatedActor,
) -> StaffUser:
    """Create a new staff account with hashed password and audit record."""
    existing = db.scalar(select(StaffUser.id).where(StaffUser.email == payload.email))
    if existing is not None:
        raise ConflictError("A staff account with this email already exists.")

    user = StaffUser(
        email=payload.email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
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
            "role": user.role,
            "is_active": user.is_active,
        },
    )
    db.commit()
    return get_staff_user(db, user.id)


def get_staff_user(db: Session, user_id: uuid.UUID) -> StaffUser:
    """Fetch a staff user with permission overrides or raise NotFoundError."""
    user = db.scalar(
        select(StaffUser)
        .options(selectinload(StaffUser.permission_overrides))
        .where(StaffUser.id == user_id)
    )
    if user is None:
        raise NotFoundError("Staff account not found.")
    return user


def list_staff_users(
    db: Session,
    *,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[StaffUser], int]:
    """List staff accounts with optional active filter."""
    stmt = select(StaffUser).options(selectinload(StaffUser.permission_overrides))
    count_stmt = select(func.count(StaffUser.id))
    if is_active is not None:
        stmt = stmt.where(StaffUser.is_active.is_(is_active))
        count_stmt = count_stmt.where(StaffUser.is_active.is_(is_active))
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
    """Update a staff user's profile, role, or active flag (revoking sessions if disabled)."""
    user = get_staff_user(db, user_id)
    old_values = {
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
    }
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
        if not payload.is_active:
            now = utc_now()
            db.execute(
                update(StaffSession)
                .where(
                    StaffSession.staff_user_id == user.id,
                    StaffSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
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


def set_permission_override(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: PermissionOverrideRequest,
    actor: AuthenticatedActor,
) -> StaffUser:
    """Upsert an explicit per-user allow/deny permission override."""
    user = get_staff_user(db, user_id)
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
        action="staff.permission_override_set",
        target_type="staff_user",
        target_id=user.id,
        old_values={"permission": payload.permission.value, "effect": old_effect},
        new_values={"permission": payload.permission.value, "effect": payload.effect},
    )
    db.commit()
    return get_staff_user(db, user.id)
