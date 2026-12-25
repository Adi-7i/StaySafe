"""ORM models keeping bookings, room allocations, occupants, and stays distinct."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    StayStatus,
)
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type


class Booking(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Reservation or walk-in booking header preserving agreed rate snapshot."""

    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("check_out_date > check_in_date", name="booking_valid_dates"),
        CheckConstraint("guest_count >= 1", name="booking_guest_count_positive"),
        CheckConstraint("agreed_nightly_rate >= 0", name="booking_rate_non_negative"),
        CheckConstraint("expected_amount >= 0", name="booking_expected_non_negative"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="booking_currency_iso3"),
        Index("ix_bookings_dates_status", "check_in_date", "check_out_date", "status"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    booking_reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    primary_guest_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("guests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    source: Mapped[BookingSource] = mapped_column(
        str_enum_type(BookingSource, name="booking_source", length=24),
        nullable=False,
        default=BookingSource.ADVANCE,
    )
    status: Mapped[BookingStatus] = mapped_column(
        str_enum_type(BookingStatus, name="booking_status", length=24),
        nullable=False,
        default=BookingStatus.PENDING,
        index=True,
    )
    check_in_date: Mapped[date] = mapped_column(Date, nullable=False)
    check_out_date: Mapped[date] = mapped_column(Date, nullable=False)
    guest_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    agreed_nightly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    external_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    cancelled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )

    occupants: Mapped[list["BookingOccupant"]] = relationship(
        back_populates="booking",
        cascade="all, delete-orphan",
    )
    allocations: Mapped[list["RoomAllocation"]] = relationship(
        back_populates="booking",
        cascade="all, delete-orphan",
        order_by="RoomAllocation.start_date.asc(), RoomAllocation.created_at.asc()",
    )
    stay: Mapped["Stay | None"] = relationship(back_populates="booking", uselist=False)


class BookingOccupant(Base, UUIDPrimaryKeyMixin):
    """Named occupant associated with a booking (primary flag marks main guest)."""

    __tablename__ = "booking_occupants"

    booking_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    guest_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("guests.id", ondelete="SET NULL"),
        nullable=True,
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    booking: Mapped[Booking] = relationship(back_populates="occupants")


class RoomAllocation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Links a booking to a physical room for half-open [start_date, end_date).

    PostgreSQL exclusion constraint (created in Alembic migration 0001 using
    ``btree_gist``) prevents overlapping active allocations (status IN
    ('reserved', 'occupied')) on the same room even under concurrent requests.
    """

    __tablename__ = "room_allocations"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="allocation_valid_dates"),
        CheckConstraint("agreed_nightly_rate >= 0", name="allocation_rate_non_negative"),
        Index("ix_room_allocations_room_dates", "room_id", "start_date", "end_date"),
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    room_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("rooms.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    agreed_nightly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[AllocationStatus] = mapped_column(
        str_enum_type(AllocationStatus, name="allocation_status", length=24),
        nullable=False,
        default=AllocationStatus.RESERVED,
        index=True,
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    release_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )

    booking: Mapped[Booking] = relationship(back_populates="allocations")


class Stay(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Physical check-in/check-out lifecycle record distinct from reservation."""

    __tablename__ = "stays"

    booking_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    status: Mapped[StayStatus] = mapped_column(
        str_enum_type(StayStatus, name="stay_status", length=24),
        nullable=False,
        default=StayStatus.ACTIVE,
        index=True,
    )
    actual_check_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actual_check_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    checked_in_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    checked_out_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    booking: Mapped[Booking] = relationship(back_populates="stay")
