"""SQLAlchemy ORM models for single hotel profile, floors, room types, and rooms."""

import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from stayeasy.core.constants import OperationalState
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Hotel(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Single-hotel configuration record enforced at the DB level."""

    __tablename__ = "hotels"
    __table_args__ = (
        CheckConstraint("singleton_key IS TRUE", name="single_hotel_only"),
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
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    default_check_in_time: Mapped[str | None] = mapped_column(String(10), nullable=True)
    default_check_out_time: Mapped[str | None] = mapped_column(String(10), nullable=True)


class Floor(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Hotel floor definition."""

    __tablename__ = "floors"

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    floor_number: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    rooms: Mapped[list["Room"]] = relationship(back_populates="floor")


class RoomType(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Room category with default capacity and base nightly rate."""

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
    max_occupancy: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    base_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    rooms: Mapped[list["Room"]] = relationship(back_populates="room_type")


class Room(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Physical hotel room with independent operational state and activation flag."""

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
        Enum(OperationalState, name="operational_state", native_enum=False, length=24),
        nullable=False,
        default=OperationalState.READY,
        index=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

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
