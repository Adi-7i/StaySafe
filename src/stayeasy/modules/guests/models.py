"""ORM model for guest profiles."""

import uuid

from sqlalchemy import Enum, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from stayeasy.core.constants import GuestIdType
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Guest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Hotel guest profile.

    Sensitive ID references are masked in API responses unless the caller holds
    ``guests:view_sensitive``. Guest ID file uploads are intentionally deferred.
    """

    __tablename__ = "guests"
    __table_args__ = (
        Index("ix_guests_full_name", "full_name"),
        Index("ix_guests_phone", "phone"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    id_type: Mapped[GuestIdType | None] = mapped_column(
        Enum(GuestIdType, name="guest_id_type", native_enum=False, length=32),
        nullable=True,
    )
    id_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
