"""ORM models for staff accounts, normalized RBAC, sessions, and login throttling."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from stayeasy.core.constants import StaffRole
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type


class Role(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Named RBAC role aggregating granular permissions."""

    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    permission_links: Mapped[list["RolePermission"]] = relationship(
        back_populates="role",
        cascade="all, delete-orphan",
    )


class PermissionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Granular permission identifier using ``resource.action`` semantics."""

    __tablename__ = "permissions"
    __table_args__ = (UniqueConstraint("resource", "action", name="uq_permissions_res_action"),)

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    resource: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_implemented: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class RolePermission(Base):
    """Many-to-many link associating roles with granted permissions."""

    __tablename__ = "role_permissions"

    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    role: Mapped[Role] = relationship(back_populates="permission_links")
    permission: Mapped[PermissionRecord] = relationship()


class StaffUser(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Hotel staff account with Argon2id password hash, status, and RBAC assignments."""

    __tablename__ = "staff_users"

    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # Primary role retained for compatibility; authorization always reads staff_roles -> roles.
    role: Mapped[StaffRole] = mapped_column(
        str_enum_type(StaffRole, name="staff_role", length=32),
        nullable=False,
        default=StaffRole.RECEPTIONIST,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deactivated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )

    role_assignments: Mapped[list["StaffRoleAssignment"]] = relationship(
        back_populates="staff_user",
        cascade="all, delete-orphan",
        foreign_keys="StaffRoleAssignment.staff_user_id",
    )
    permission_overrides: Mapped[list["StaffPermissionOverride"]] = relationship(
        back_populates="staff_user",
        cascade="all, delete-orphan",
        foreign_keys="StaffPermissionOverride.staff_user_id",
    )


class StaffRoleAssignment(Base):
    """Many-to-many assignment of RBAC roles to staff accounts."""

    __tablename__ = "staff_roles"
    __table_args__ = (Index("ix_staff_roles_role_id", "role_id"),)

    staff_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("roles.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    assigned_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    staff_user: Mapped[StaffUser] = relationship(
        back_populates="role_assignments",
        foreign_keys=[staff_user_id],
    )
    role: Mapped[Role] = relationship()


class AdminBootstrapState(Base, UUIDPrimaryKeyMixin):
    """Singleton record of terminal provisioning or migration reconciliation."""

    __tablename__ = "admin_bootstrap_state"
    __table_args__ = (
        CheckConstraint("singleton_key = 1", name="singleton"),
        CheckConstraint(
            "(source = 'terminal' AND staff_user_id IS NOT NULL "
            "AND prior_admin_count = 0 AND prior_bootstrap_events = 0) OR "
            "(source = 'reconciled' AND staff_user_id IS NULL AND prior_admin_count >= 0 "
            "AND prior_bootstrap_events >= 0 AND (prior_admin_count + prior_bootstrap_events > 0))",
            name="evidence",
        ),
    )

    singleton_key: Mapped[int] = mapped_column(SmallInteger, unique=True, server_default="1")
    source: Mapped[str] = mapped_column(String(16))
    staff_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    prior_admin_count: Mapped[int] = mapped_column(Integer, server_default="0")
    prior_bootstrap_events: Mapped[int] = mapped_column(Integer, server_default="0")


class StaffPermissionOverride(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Optional per-user allow/deny override layered on top of role permissions."""

    __tablename__ = "staff_permission_overrides"
    __table_args__ = (
        UniqueConstraint("staff_user_id", "permission", name="uq_staff_perm_override"),
        CheckConstraint("effect IN ('allow', 'deny')", name="valid_override_effect"),
    )

    staff_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    permission: Mapped[str] = mapped_column(String(64), nullable=False)
    effect: Mapped[str] = mapped_column(String(10), nullable=False)
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )

    staff_user: Mapped[StaffUser] = relationship(
        back_populates="permission_overrides",
        foreign_keys=[staff_user_id],
    )


class StaffSession(Base, UUIDPrimaryKeyMixin):
    """Server-side opaque bearer token session (only SHA-256 token hash is stored)."""

    __tablename__ = "staff_sessions"
    __table_args__ = (
        Index("ix_staff_sessions_user_active", "staff_user_id", "revoked_at"),
        Index("ix_staff_sessions_expires_at", "expires_at"),
    )

    staff_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    revocation_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)


class LoginAttempt(Base, UUIDPrimaryKeyMixin):
    """PostgreSQL-backed bounded login throttling state (no Redis required).

    Stores SHA-256 hash of normalized identifier (never plaintext emails/passwords)
    paired with client source IP key to avoid permanent lockouts from third parties.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (
        UniqueConstraint("identifier_hash", "source_ip_key", name="uq_login_attempts_id_ip"),
        CheckConstraint("failed_count >= 0", name="login_failed_count_non_negative"),
        Index("ix_login_attempts_throttled_until", "throttled_until"),
    )

    identifier_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_ip_key: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    throttled_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
