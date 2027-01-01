"""Terminal-only recovery of an existing administrator credential."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.logging import correlation_id_var
from stayeasy.modules.accounts.bootstrap import (
    _bootstrap_role,
    read_initialization_state,
)
from stayeasy.modules.accounts.models import Role, StaffUser
from stayeasy.modules.accounts.schemas import normalize_staff_email
from stayeasy.modules.accounts.service import (
    _active_account,
    _administrator_account,
    _rotate_credential,
    get_staff_user,
)
from stayeasy.modules.audit.service import record_audit

RECOVERY_ACTION = "auth.admin_password_reset"


@dataclass(frozen=True)
class RecoveryTarget:
    user_id: uuid.UUID
    is_active: bool
    all_administrators_inactive: bool
    email: str = field(repr=False)
    credential_version: str = field(repr=False)


def _require_initialization(db: Session) -> None:
    if read_initialization_state(db) is None:
        raise ConflictError(
            "Durable administrator initialization evidence is missing.",
            code="bootstrap_state_inconsistent",
        )


def _validate_administrator(user: StaffUser, canonical_role: Role) -> None:
    assigned_ids = {assignment.role_id for assignment in user.role_assignments}
    if user.role != StaffRole.ADMIN and canonical_role.id not in assigned_ids:
        raise ForbiddenError("The selected account is not an administrator.")
    if (
        user.role != StaffRole.ADMIN
        or (assigned_ids and canonical_role.id not in assigned_ids)
        or (user.is_active and user.deactivated_at is not None)
    ):
        raise ConflictError(
            "The administrator record is inconsistent.", code="recovery_target_invalid"
        )


def preview_admin_recovery(db: Session, identifier: str) -> RecoveryTarget:
    _require_initialization(db)
    role = _bootstrap_role(db, lock=False)
    selector = identifier.strip()
    try:
        account_id = uuid.UUID(selector)
    except ValueError:
        try:
            email = normalize_staff_email(selector)
            if len(email) > 255:
                raise ValueError
        except ValueError:
            raise BadRequestError("Enter a staff account UUID or a valid login email.") from None
        match = func.lower(func.btrim(StaffUser.email)) == email
    else:
        match = StaffUser.id == account_id
    ids = db.scalars(select(StaffUser.id).where(match).limit(2)).all()
    if not ids:
        raise NotFoundError("The selected staff account was not found.")
    if len(ids) != 1:
        raise BadRequestError("The identifier matches multiple staff accounts. Use the exact UUID.")
    user = get_staff_user(db, ids[0])
    _validate_administrator(user, role)
    active = db.scalar(
        select(StaffUser.id)
        .where(
            _administrator_account(),
            StaffUser.is_active.is_(True),
            StaffUser.deactivated_at.is_(None),
        )
        .limit(1)
    )
    return RecoveryTarget(
        user.id, _active_account(user), active is None, user.email, user.password_hash
    )


def recover_admin_password(
    db: Session,
    *,
    target: RecoveryTarget,
    password: str,
    settings: Settings,
    operator_uid: int | None = None,
) -> int:
    correlation = correlation_id_var.set(correlation_id_var.get() or uuid.uuid4().hex)
    try:
        with unit_of_work(db):
            role = _bootstrap_role(db, lock=True)
            _require_initialization(db)
            user = get_staff_user(db, target.user_id, lock=True)
            _validate_administrator(user, role)
            if (
                user.email != target.email
                or user.password_hash != target.credential_version
                or _active_account(user) != target.is_active
            ):
                raise ConflictError(
                    "The administrator changed during confirmation. Start again.",
                    code="recovery_target_changed",
                )
            revoked = _rotate_credential(
                db,
                user,
                password=password,
                settings=settings,
                actor_id=None,
                reason="operator_admin_password_reset",
            )
            evidence: dict[str, object] = {
                "source": "terminal_cli",
                "role": StaffRole.ADMIN,
                "is_active": target.is_active,
                "changed_at": user.password_changed_at,
                "sessions_revoked": revoked,
                "outcome": "recovered",
            }
            if operator_uid is not None:
                evidence["operator_uid"] = operator_uid
            record_audit(
                db,
                actor_id=None,
                action=RECOVERY_ACTION,
                target_type="staff_user",
                target_id=user.id,
                new_values=evidence,
            )
    finally:
        correlation_id_var.reset(correlation)
    return revoked
