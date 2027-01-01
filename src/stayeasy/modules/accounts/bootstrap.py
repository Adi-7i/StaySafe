"""Atomic initial administrator provisioning through the existing account services."""

import uuid

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import BadRequestError, ConflictError
from stayeasy.core.logging import correlation_id_var
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import (
    AdminBootstrapState,
    PermissionRecord,
    Role,
    RolePermission,
    StaffUser,
)
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import normalize_staff_email, normalize_staff_name
from stayeasy.modules.accounts.service import (
    _administrator_account,
    _create_staff_identity,
    _validate_policy_or_400,
)
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.audit.service import record_audit

BOOTSTRAP_ACTION = "auth.admin_bootstrapped"
_LEGACY_ACTION = "auth.bootstrap_admin_created"
_STAFF_MANAGEMENT_PERMISSIONS = {
    Permission.STAFF_READ,
    Permission.STAFF_CREATE,
    Permission.STAFF_UPDATE,
    Permission.ROLES_MANAGE,
}


class BootstrapCompatibilityError(Exception):
    """Provisioning schema or canonical administrator configuration is incompatible."""


class BootstrapIdentity(BaseModel):
    email: str = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=150)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        return normalize_staff_email(value)

    @field_validator("full_name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return normalize_staff_name(value)


def bootstrap_identity(email: str, full_name: str) -> BootstrapIdentity:
    try:
        return BootstrapIdentity(email=email.strip(), full_name=full_name.strip())
    except ValidationError:
        raise BadRequestError("Enter a valid staff email address and full name.") from None


def validate_bootstrap_password(password: str, *, email: str, settings: Settings) -> None:
    _validate_policy_or_400(password, email=email, settings=settings)


def _bootstrap_role(db: Session, *, lock: bool) -> Role:
    statement = select(Role).where(Role.code == StaffRole.ADMIN)
    role = db.scalar(statement.with_for_update() if lock else statement)
    if role is None or not role.is_system:
        raise BootstrapCompatibilityError("The canonical administrator role is unavailable.")
    granted = set(
        db.scalars(
            select(PermissionRecord.code)
            .join(RolePermission, RolePermission.permission_id == PermissionRecord.id)
            .where(RolePermission.role_id == role.id, PermissionRecord.is_implemented.is_(True))
        )
    )
    if not granted >= _STAFF_MANAGEMENT_PERMISSIONS:
        raise BootstrapCompatibilityError("The administrator role lacks required staff grants.")
    return role


def read_initialization_state(db: Session) -> AdminBootstrapState | None:
    markers = db.scalars(select(AdminBootstrapState).limit(2)).all()
    if markers:
        marker = markers[0]
        if (
            len(markers) > 1
            or marker.singleton_key != 1
            or marker.source not in {"terminal", "reconciled"}
        ):
            raise ConflictError(
                "Administrator initialization evidence is inconsistent.",
                code="bootstrap_state_inconsistent",
            )
        if marker.source == "terminal" and not db.scalar(
            select(AuditLog.id)
            .where(
                AuditLog.action == BOOTSTRAP_ACTION,
                AuditLog.target_id == str(marker.staff_user_id),
                AuditLog.new_values["bootstrap_id"].as_string() == str(marker.id),
            )
            .limit(1)
        ):
            raise ConflictError(
                "Administrator initialization evidence is inconsistent.",
                code="bootstrap_state_inconsistent",
            )
        return marker
    return None


def _ensure_uninitialized(db: Session) -> None:
    if read_initialization_state(db) is not None:
        raise ConflictError(
            "Administrator initialization was already recorded.", code="already_initialized"
        )
    if db.scalar(select(StaffUser.id).where(_administrator_account()).limit(1)) is not None:
        raise ConflictError("An administrator account already exists.", code="initial_admin_exists")
    if (
        db.scalar(
            select(AuditLog.id)
            .where(AuditLog.action.in_([BOOTSTRAP_ACTION, _LEGACY_ACTION]))
            .limit(1)
        )
        is not None
    ):
        raise ConflictError(
            "Administrator initialization history exists without its durable marker.",
            code="bootstrap_state_inconsistent",
        )


def check_initial_admin_available(db: Session) -> None:
    """Read-only eligibility check before prompting for credentials."""
    _bootstrap_role(db, lock=False)
    _ensure_uninitialized(db)


def bootstrap_initial_admin(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    settings: Settings,
    operator_uid: int | None = None,
) -> uuid.UUID:
    """Create the account, singleton marker, and audit event in one transaction."""
    identity = bootstrap_identity(email, full_name)
    validate_bootstrap_password(password, email=identity.email, settings=settings)
    correlation = correlation_id_var.set(correlation_id_var.get() or uuid.uuid4().hex)
    try:
        with unit_of_work(db):
            role = _bootstrap_role(db, lock=True)
            _ensure_uninitialized(db)
            if (
                db.scalar(
                    select(StaffUser.id)
                    .where(func.lower(func.btrim(StaffUser.email)) == identity.email)
                    .limit(1)
                )
                is not None
            ):
                raise ConflictError(
                    "A staff account with this email already exists.", code="duplicate_email"
                )
            user = _create_staff_identity(
                db,
                email=identity.email,
                full_name=identity.full_name,
                password=password,
                settings=settings,
                roles=[role],
                assigned_by_id=None,
            )
            recorded_at = utc_now()
            marker = AdminBootstrapState(
                source="terminal", staff_user_id=user.id, recorded_at=recorded_at
            )
            db.add(marker)
            db.flush()
            evidence: dict[str, object] = {
                "bootstrap_id": marker.id,
                "role": StaffRole.ADMIN,
                "source": "terminal_cli",
                "recorded_at": recorded_at,
                "outcome": "created",
            }
            if operator_uid is not None:
                evidence["operator_uid"] = operator_uid
            record_audit(
                db,
                actor_id=None,
                action=BOOTSTRAP_ACTION,
                target_type="staff_user",
                target_id=user.id,
                new_values=evidence,
            )
            user_id = user.id
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_admin_bootstrap_state_singleton_key":
            raise ConflictError(
                "Another administrator initialization committed.", code="already_initialized"
            ) from None
        if constraint == "uq_staff_users_email":
            raise ConflictError(
                "A staff account with this email already exists.", code="duplicate_email"
            ) from None
        raise
    finally:
        correlation_id_var.reset(correlation)
    return user_id
