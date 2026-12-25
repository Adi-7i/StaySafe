"""SQLAlchemy ORM models for staff accounts, sessions, and permission overrides."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from stayeasy.core.constants import StaffRole
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin


class StaffUser(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Hotel staff account with role and active/disabled status."""

    __tablename__ = "staff_users"

    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[StaffRole] = mapped_column(
        Enum(StaffRole, name="staff_role", native_enum=False, length=32),
        nullable=False,
        default=StaffRole.RECEPTIONIST,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    permission_overrides: Mapped[list["StaffPermissionOverride"]] = relationship(
        back_populates="staff_user",
        cascade="all, delete-orphan",
        foreign_keys="StaffPermissionOverride.staff_user_id",
    )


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
    __table_args__ = (Index("ix_staff_sessions_user_active", "staff_user_id", "revoked_at"),)

    staff_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
