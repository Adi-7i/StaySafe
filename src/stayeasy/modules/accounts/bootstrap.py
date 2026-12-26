"""Concurrency-safe initial administrator bootstrap (CLI-only, never public API)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.exceptions import BadRequestError, ConflictError
from stayeasy.core.security import hash_password, validate_password_policy
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import Role, StaffRoleAssignment, StaffUser
from stayeasy.modules.audit.service import record_audit


def bootstrap_initial_admin(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    settings: Settings,
) -> uuid.UUID:
    """Create the initial administrator transactionally if no admin exists yet.

    Refuses to run if any active administrator already exists, preventing
    duplicate initial-admin creation or accidental overwrites. Never prints
    or audits passwords or hashes.
    """
    normalized_email = email.strip().lower()
    if "@" not in normalized_email or "." not in normalized_email.split("@", 1)[-1]:
        raise BadRequestError("Invalid administrator email address.")
    cleaned_name = full_name.strip()
    if len(cleaned_name) < 2:
        raise BadRequestError("Administrator full name must be at least 2 characters.")
    try:
        validate_password_policy(
            password,
            email=normalized_email,
            min_length=settings.password_min_length,
            max_length=settings.password_max_length,
        )
    except ValueError as exc:
        raise BadRequestError(str(exc), code="weak_password") from exc

    # Serialize bootstrap and privileged staff changes on the same schema-local role row.
    admin_role = db.scalar(select(Role).where(Role.code == StaffRole.ADMIN.value).with_for_update())
    if admin_role is None:
        raise RuntimeError(
            "Admin role is missing. Apply Alembic migration 0002_phase04_auth_rbac first."
        )

    existing_admin = db.scalar(
        select(StaffUser.id)
        .join(StaffRoleAssignment, StaffRoleAssignment.staff_user_id == StaffUser.id)
        .where(
            StaffRoleAssignment.role_id == admin_role.id,
            StaffUser.is_active.is_(True),
        )
        .limit(1)
    )
    if existing_admin is not None:
        raise ConflictError(
            "An active administrator account already exists. Bootstrap aborted.",
            code="initial_admin_exists",
        )

    existing_email = db.scalar(select(StaffUser.id).where(StaffUser.email == normalized_email))
    if existing_email is not None:
        raise ConflictError(
            "A staff account with this email already exists.",
            code="duplicate_email",
        )

    now = utc_now()
    user = StaffUser(
        email=normalized_email,
        full_name=cleaned_name,
        password_hash=hash_password(
            password,
            time_cost=settings.argon2_time_cost,
            memory_cost_kib=settings.argon2_memory_cost_kib,
            parallelism=settings.argon2_parallelism,
        ),
        role=StaffRole.ADMIN,
        is_active=True,
        password_changed_at=now,
    )
    db.add(user)
    db.flush()
    db.add(
        StaffRoleAssignment(
            staff_user_id=user.id,
            role_id=admin_role.id,
            assigned_by_id=None,
            assigned_at=now,
        )
    )
    record_audit(
        db,
        actor_id=None,
        action="auth.bootstrap_admin_created",
        target_type="staff_user",
        target_id=user.id,
        new_values={
            "email": user.email,
            "full_name": user.full_name,
            "role": StaffRole.ADMIN.value,
        },
    )
    db.commit()
    return user.id
