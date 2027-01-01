"""Property-scoped banquet inventory and configuration."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from stayeasy.core.constants import ClimateType
from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type
from stayeasy.core.time import utc_now


class HallCondition(StrEnum):
    READY = "ready"
    MAINTENANCE = "maintenance"


class ChargingBasis(StrEnum):
    HOURLY = "hourly"
    SESSION = "session"
    FULL_DAY = "full_day"


HALL_AUDIT_TARGET = "banquet_hall"
RATE_AUDIT_TARGET = "banquet_hall_rate"
EVENT_TYPE_AUDIT_TARGET = "banquet_event_type"


class StaffAttributionMixin:
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT"), nullable=False
    )
    updated_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT"), nullable=False
    )


class BanquetHall(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    __tablename__ = "banquet_halls"
    __table_args__ = (
        UniqueConstraint("hotel_id", "code", name="uq_banquet_halls_hotel_code"),
        UniqueConstraint("id", "hotel_id", name="uq_banquet_halls_id_hotel"),
        UniqueConstraint("id", "max_capacity", name="uq_banquet_halls_id_capacity"),
        ForeignKeyConstraint(
            ["floor_id", "hotel_id"],
            ["floors.id", "floors.hotel_id"],
            name="fk_banquet_halls_floor_property",
            ondelete="RESTRICT",
        ),
        CheckConstraint("code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name="code_format"),
        CheckConstraint("length(btrim(name)) > 0", name="name_required"),
        CheckConstraint("length(btrim(location)) > 0", name="location_required"),
        CheckConstraint("max_capacity > 0", name="capacity_positive"),
        CheckConstraint(
            "floor_area_sqm > 0 AND floor_area_sqm < 100000000",
            name="floor_area_positive_finite",
        ),
        CheckConstraint("climate_type IN ('ac', 'non_ac')", name="climate_valid"),
        CheckConstraint(
            "operational_condition IN ('ready', 'maintenance')", name="condition_valid"
        ),
        CheckConstraint(
            "CASE WHEN coalesce(array_ndims(facilities), 1) = 1 THEN "
            "cardinality(facilities) <= 24 AND array_position(facilities, NULL) IS NULL "
            "AND array_position(facilities, '') IS NULL ELSE false END",
            name="facilities_bounded",
        ),
        CheckConstraint(
            "operating_open_minute >= 0 AND operating_open_minute < 1440 "
            "AND operating_duration_minutes BETWEEN 1 AND 1440",
            name="operating_hours_valid",
        ),
        Index("ix_banquet_halls_hotel_name_id", "hotel_id", "name", "id"),
        Index("ix_banquet_halls_floor", "floor_id"),
        Index("ix_banquet_halls_hotel_capacity", "hotel_id", "max_capacity"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("hotels.id", ondelete="RESTRICT"), nullable=False
    )
    floor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    location: Mapped[str] = mapped_column(String(200))
    max_capacity: Mapped[int] = mapped_column(Integer)
    floor_area_sqm: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    climate_type: Mapped[ClimateType] = mapped_column(
        str_enum_type(ClimateType, name="banquet_climate", length=16)
    )
    classification: Mapped[str | None] = mapped_column(String(80))
    facilities: Mapped[list[str]] = mapped_column(ARRAY(String(80)), default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    operational_condition: Mapped[HallCondition] = mapped_column(
        str_enum_type(HallCondition, name="banquet_hall_condition", length=16),
        default=HallCondition.READY,
    )

    operating_open_minute: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    operating_duration_minutes: Mapped[int] = mapped_column(Integer, server_default=text("1440"))
    operating_hours_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class BanquetHallLayout(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    __tablename__ = "banquet_hall_layouts"
    __table_args__ = (
        UniqueConstraint("id", "hall_id", name="uq_banquet_layouts_id_hall"),
        ForeignKeyConstraint(
            ["hall_id", "hall_capacity"],
            ["banquet_halls.id", "banquet_halls.max_capacity"],
            name="fk_banquet_layouts_hall_capacity",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        CheckConstraint("length(btrim(name)) > 0", name="name_required"),
        CheckConstraint(
            "max_capacity > 0 AND max_capacity <= hall_capacity", name="capacity_valid"
        ),
        Index("uq_banquet_layouts_hall_name", "hall_id", func.lower(text("name")), unique=True),
        Index("ix_banquet_layouts_hall_name_id", "hall_id", "name", "id"),
    )

    hall_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    hall_capacity: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(80))
    max_capacity: Mapped[int] = mapped_column(Integer)


class BanquetHallRate(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    __tablename__ = "banquet_hall_rates"
    __table_args__ = (
        UniqueConstraint("id", "hotel_id", name="uq_banquet_rates_id_hotel"),
        ForeignKeyConstraint(
            ["hall_id", "hotel_id"],
            ["banquet_halls.id", "banquet_halls.hotel_id"],
            name="fk_banquet_rates_hall_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["hotel_id", "active_currency_code"],
            ["hotels.id", "hotels.currency_code"],
            name="fk_banquet_rates_active_property_currency",
            ondelete="RESTRICT",
        ),
        CheckConstraint("amount >= 0 AND amount < 10000000000", name="amount_non_negative_finite"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint("charging_basis IN ('hourly', 'session', 'full_day')", name="basis_valid"),
        Index(
            "uq_banquet_rates_active_basis",
            "hall_id",
            "charging_basis",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        Index(
            "ix_banquet_rates_hall_basis_effective", "hall_id", "charging_basis", "effective_from"
        ),
        Index(
            "ix_banquet_rates_active_currency",
            "hotel_id",
            "active_currency_code",
            postgresql_where=text("active_currency_code IS NOT NULL"),
        ),
    )

    hall_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    hotel_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    charging_basis: Mapped[ChargingBasis] = mapped_column(
        str_enum_type(ChargingBasis, name="banquet_charging_basis", length=16)
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency_code: Mapped[str] = mapped_column(String(3))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    active_currency_code: Mapped[str | None] = mapped_column(
        String(3), Computed("CASE WHEN is_active THEN currency_code END", persisted=True)
    )
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class EventType(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    __tablename__ = "event_types"
    __table_args__ = (
        UniqueConstraint("id", "hotel_id", name="uq_event_types_id_hotel"),
        UniqueConstraint("hotel_id", "code", name="uq_event_types_hotel_code"),
        CheckConstraint("code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name="code_format"),
        CheckConstraint("length(btrim(name)) > 0", name="name_required"),
        Index("ix_event_types_hotel_name_id", "hotel_id", "name", "id"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("hotels.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
