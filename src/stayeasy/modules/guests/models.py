"""ORM models for reusable guest profiles and masked identification references."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from stayeasy.core.constants import GuestIdType, IdVerificationStatus
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type


class Guest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Reusable person-level guest profile (never stores booking-specific fields).

    Phone numbers and emails are intentionally NOT unique so shared/family
    contact details remain valid. Duplicate detection assists staff without
    automatic merging.
    """

    __tablename__ = "guests"
    __table_args__ = (
        UniqueConstraint("id", "hotel_id", name="uq_guests_id_hotel"),
        Index("ix_guests_full_name", "full_name"),
        Index("ix_guests_normalized_name", "normalized_name"),
        Index("ix_guests_phone", "phone"),
        Index("ix_guests_phone_normalized", "phone_normalized"),
        Index("ix_guests_is_archived", "is_archived"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    phone_normalized: Mapped[str | None] = mapped_column(String(24), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    nationality: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Legacy optional reference fields preserved for backward compatibility.
    id_type: Mapped[GuestIdType | None] = mapped_column(
        str_enum_type(GuestIdType, name="guest_id_type", length=32),
        nullable=True,
    )
    id_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    archive_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )

    identification_references: Mapped[list["GuestIdentificationReference"]] = relationship(
        back_populates="guest",
        cascade="save-update, merge",
        order_by="GuestIdentificationReference.created_at.desc()",
    )


class GuestIdentificationReference(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Privacy-minimized, masked-only identification reference for a guest.

    Stores ONLY masked document references (never full Aadhaar/ID numbers or
    uploaded document images).
    """

    __tablename__ = "guest_identification_references"
    __table_args__ = (
        CheckConstraint(
            "verification_status <> 'verified' OR verified_at IS NOT NULL",
            name="id_ref_verified_requires_timestamp",
        ),
        Index("ix_guest_id_refs_guest_id", "guest_id"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    guest_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("guests.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_type: Mapped[GuestIdType] = mapped_column(
        str_enum_type(GuestIdType, name="guest_id_type", length=32),
        nullable=False,
    )
    masked_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_status: Mapped[IdVerificationStatus] = mapped_column(
        str_enum_type(IdVerificationStatus, name="id_verification_status", length=24),
        nullable=False,
        default=IdVerificationStatus.UNVERIFIED,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    guest: Mapped[Guest] = relationship(back_populates="identification_references")
