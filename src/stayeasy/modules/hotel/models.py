"""SQLAlchemy ORM models for single-hotel property, floors, room types, rooms, and history."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from stayeasy.core.constants import ClimateType, OperationalState
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type
from stayeasy.core.time import utc_now


class Hotel(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Single-hotel property configuration record enforced at the DB level."""

    __tablename__ = "hotels"
    __table_args__ = (
        CheckConstraint("singleton_key IS TRUE", name="single_hotel_only"),
        UniqueConstraint("id", "currency_code", name="uq_hotels_id_currency"),
        CheckConstraint(
            "currency_code ~ '^[A-Z]{3}$'",
            name="hotel_currency_iso3",
        ),
    )

    singleton_key: Mapped[bool] = mapped_column(Boolean, nullable=False, unique=True, default=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(24), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    default_check_in_time: Mapped[str | None] = mapped_column(String(10), nullable=True)
    default_check_out_time: Mapped[str | None] = mapped_column(String(10), nullable=True)


class Floor(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Hotel floor definition (supports basements, ground floor, and upper levels)."""

    __tablename__ = "floors"
    __table_args__ = (
        Index("ix_floors_display_order", "display_order", "floor_number"),
        UniqueConstraint("id", "hotel_id", name="uq_floors_id_hotel"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    floor_number: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    rooms: Mapped[list["Room"]] = relationship(back_populates="floor")


class RoomType(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Authoritative room classification (capacity, base rate, AC/non-AC)."""

    __tablename__ = "room_types"
    __table_args__ = (
        CheckConstraint("max_occupancy >= 1", name="room_type_capacity_positive"),
        CheckConstraint("base_rate >= 0", name="room_type_base_rate_non_negative"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    climate_type: Mapped[ClimateType] = mapped_column(
        str_enum_type(ClimateType, name="climate_type", length=16),
        nullable=False,
        default=ClimateType.NON_AC,
    )
    max_occupancy: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    base_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    rooms: Mapped[list["Room"]] = relationship(back_populates="room_type")


class Room(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Physical room separating inventory activation from operational condition.

    Reservation/occupancy state (AVAILABLE/RESERVED/OCCUPIED) is NEVER stored
    as a mutable column here; it is derived strictly from booking allocations
    and active stay records.
    """

    __tablename__ = "rooms"
    __table_args__ = (
        CheckConstraint(
            "capacity_override IS NULL OR capacity_override >= 1",
            name="room_capacity_override_positive",
        ),
        CheckConstraint(
            "base_rate_override IS NULL OR base_rate_override >= 0",
            name="room_base_rate_override_non_negative",
        ),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    room_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    floor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("floors.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    room_type_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("room_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    capacity_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    base_rate_override: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    operational_state: Mapped[OperationalState] = mapped_column(
        str_enum_type(OperationalState, name="operational_state", length=24),
        nullable=False,
        default=OperationalState.READY,
        index=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deactivated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    deactivation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    floor: Mapped[Floor] = relationship(back_populates="rooms")
    room_type: Mapped[RoomType] = relationship(back_populates="rooms")

    @property
    def effective_capacity(self) -> int:
        return (
            self.capacity_override
            if self.capacity_override is not None
            else self.room_type.max_occupancy
        )

    @property
    def effective_base_rate(self) -> Decimal:
        return (
            self.base_rate_override
            if self.base_rate_override is not None
            else self.room_type.base_rate
        )

    @property
    def rate_source(self) -> str:
        return "room_override" if self.base_rate_override is not None else "room_type"

    @property
    def climate_type(self) -> ClimateType:
        # Single authoritative source on RoomType avoids conflicting duplicate flags.
        return self.room_type.climate_type


class RoomOperationalConditionHistory(Base, UUIDPrimaryKeyMixin):
    """Append-only history of room operational condition transitions."""

    __tablename__ = "room_operational_condition_history"
    __table_args__ = (Index("ix_room_op_cond_hist_room_time", "room_id", "occurred_at"),)

    room_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("rooms.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    from_condition: Mapped[OperationalState] = mapped_column(
        str_enum_type(OperationalState, name="operational_state", length=24),
        nullable=False,
    )
    to_condition: Mapped[OperationalState] = mapped_column(
        str_enum_type(OperationalState, name="operational_state", length=24),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
