"""Property-scoped banquet customers, agreements and actual occupancy."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type
from stayeasy.modules.banquet.models import ChargingBasis, StaffAttributionMixin

BOOKING_AUDIT_TARGET = "banquet_booking"
CUSTOMER_AUDIT_TARGET = "banquet_customer"
OCCUPANCY_UNIQUE = "uq_banquet_bookings_in_progress_hall"


class CustomerKind(StrEnum):
    INDIVIDUAL = "individual"
    ORGANIZATION = "organization"


class BookingState(StrEnum):
    PROVISIONAL = "provisional"
    CONFIRMED = "confirmed"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class BanquetCustomer(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    __tablename__ = "banquet_customers"
    __table_args__ = (
        UniqueConstraint("id", "hotel_id", name="uq_banquet_customers_id_hotel"),
        ForeignKeyConstraint(
            ["guest_id", "hotel_id"],
            ["guests.id", "guests.hotel_id"],
            name="fk_banquet_customers_guest_property",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(kind = 'individual' AND organization_name IS NULL) OR "
            "(kind = 'organization' AND guest_id IS NULL AND organization_name IS NOT NULL "
            "AND length(btrim(organization_name)) > 0)",
            name="kind_valid",
        ),
        CheckConstraint(
            "(guest_id IS NULL AND primary_name IS NOT NULL AND length(btrim(primary_name)) > 0 "
            "AND phone IS NOT NULL AND phone ~ '^[+]?[0-9]{7,15}$') OR "
            "(guest_id IS NOT NULL AND primary_name IS NULL AND phone IS NULL "
            "AND email IS NULL AND address IS NULL)",
            name="primary_contact_valid",
        ),
        CheckConstraint(
            "(alternate_name IS NULL AND alternate_phone IS NULL AND alternate_email IS NULL) OR "
            "(alternate_name IS NOT NULL AND length(btrim(alternate_name)) > 0 "
            "AND alternate_phone IS NOT NULL AND alternate_phone ~ '^[+]?[0-9]{7,15}$')",
            name="alternate_contact_valid",
        ),
        Index(
            "uq_banquet_customers_guest",
            "guest_id",
            unique=True,
            postgresql_where=text("guest_id IS NOT NULL"),
        ),
        Index("ix_banquet_customers_hotel_kind", "hotel_id", "kind"),
        Index("ix_banquet_customers_phone", "phone"),
        Index("ix_banquet_customers_email", "email"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("hotels.id", ondelete="RESTRICT"))
    kind: Mapped[CustomerKind] = mapped_column(
        str_enum_type(CustomerKind, name="banquet_customer_kind", length=16)
    )
    guest_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    organization_name: Mapped[str | None] = mapped_column(String(150))
    primary_name: Mapped[str | None] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(24))
    email: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(String(500))
    alternate_name: Mapped[str | None] = mapped_column(String(150))
    alternate_phone: Mapped[str | None] = mapped_column(String(24))
    alternate_email: Mapped[str | None] = mapped_column(String(255))


class BanquetBooking(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    """An event agreement whose UUID is also its B03 reservation owner."""

    __tablename__ = "banquet_bookings"
    __table_args__ = (
        UniqueConstraint(
            "id", "hotel_id", "customer_id", name="uq_banquet_booking_financial_owner"
        ),
        ForeignKeyConstraint(
            ["id", "hotel_id"],
            ["banquet_reservations.id", "banquet_reservations.hotel_id"],
            name="fk_banquet_bookings_owner_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["customer_id", "hotel_id"],
            ["banquet_customers.id", "banquet_customers.hotel_id"],
            name="fk_banquet_bookings_customer_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["event_type_id", "hotel_id"],
            ["event_types.id", "event_types.hotel_id"],
            name="fk_banquet_bookings_event_type_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["hall_id", "hotel_id"],
            ["banquet_halls.id", "banquet_halls.hotel_id"],
            name="fk_banquet_bookings_hall_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["layout_id", "hall_id"],
            ["banquet_hall_layouts.id", "banquet_hall_layouts.hall_id"],
            name="fk_banquet_bookings_layout_hall",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["allocation_id", "id", "hall_id"],
            [
                "banquet_allocations.id",
                "banquet_allocations.reservation_id",
                "banquet_allocations.hall_id",
            ],
            name="fk_banquet_bookings_owned_allocation",
            deferrable=True,
            initially="DEFERRED",
        ),
        ForeignKeyConstraint(
            ["rate_id", "hotel_id"],
            ["banquet_hall_rates.id", "banquet_hall_rates.hotel_id"],
            name="fk_banquet_bookings_rate_property",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "reference ~ '^BQT-[0-9]{4}-[A-F0-9]{32}$' "
            "AND source ~ '^[A-Z][A-Z0-9_-]{0,31}$' AND length(btrim(event_name)) > 0",
            name="identity_valid",
        ),
        CheckConstraint(
            "isfinite(start_at) AND isfinite(end_at) AND start_at < end_at "
            "AND setup_minutes BETWEEN 0 AND 10080 AND cleanup_minutes BETWEEN 0 AND 10080 "
            "AND guest_count > 0",
            name="schedule_valid",
        ),
        CheckConstraint(
            "(confirmed_at IS NULL AND confirmed_by_id IS NULL AND allocation_id IS NULL "
            "AND agreed_basis IS NULL AND agreed_rate IS NULL AND currency_code IS NULL "
            "AND rate_effective_from IS NULL AND agreed_at IS NULL AND agreed_by_id IS NULL) OR "
            "(confirmed_at IS NOT NULL AND confirmed_by_id IS NOT NULL "
            "AND allocation_id IS NOT NULL "
            "AND rate_id IS NOT NULL AND agreed_basis IS NOT NULL "
            "AND agreed_basis IN ('hourly','session','full_day') "
            "AND agreed_rate IS NOT NULL AND agreed_rate >= 0 AND agreed_rate < 10000000000 "
            "AND currency_code IS NOT NULL AND currency_code ~ '^[A-Z]{3}$' "
            "AND rate_effective_from IS NOT NULL AND agreed_at IS NOT NULL "
            "AND agreed_by_id IS NOT NULL)",
            name="agreement_valid",
        ),
        CheckConstraint(
            "(status = 'provisional' AND confirmed_at IS NULL AND actual_start_at IS NULL "
            "AND actual_end_at IS NULL AND cancelled_at IS NULL) OR "
            "(status = 'confirmed' AND confirmed_at IS NOT NULL AND actual_start_at IS NULL "
            "AND actual_end_at IS NULL AND cancelled_at IS NULL) OR "
            "(status = 'in_progress' AND confirmed_at IS NOT NULL AND actual_start_at IS NOT NULL "
            "AND actual_end_at IS NULL AND cancelled_at IS NULL) OR "
            "(status = 'completed' AND confirmed_at IS NOT NULL AND actual_start_at IS NOT NULL "
            "AND actual_end_at IS NOT NULL AND cancelled_at IS NULL) OR "
            "(status = 'cancelled' AND cancelled_at IS NOT NULL "
            "AND actual_start_at IS NULL AND actual_end_at IS NULL)",
            name="state_valid",
        ),
        CheckConstraint(
            "(actual_start_at IS NULL AND started_by_id IS NULL) OR "
            "(actual_start_at IS NOT NULL AND started_by_id IS NOT NULL "
            "AND actual_start_at >= confirmed_at AND actual_start_at >= start_at "
            "AND actual_start_at < end_at)",
            name="start_valid",
        ),
        CheckConstraint(
            "(actual_end_at IS NULL AND completed_by_id IS NULL AND cleanup_until IS NULL "
            "AND cleanup_conflicts IS NULL) OR "
            "(actual_end_at IS NOT NULL AND actual_start_at IS NOT NULL "
            "AND actual_end_at >= actual_start_at AND completed_by_id IS NOT NULL "
            "AND cleanup_until IS NOT NULL AND cleanup_until >= actual_end_at "
            "AND cleanup_conflicts IS NOT NULL AND cleanup_conflicts >= 0)",
            name="completion_valid",
        ),
        CheckConstraint(
            "(cancelled_at IS NULL AND cancelled_by_id IS NULL AND cancellation_reason IS NULL) OR "
            "(cancelled_at IS NOT NULL AND cancelled_by_id IS NOT NULL "
            "AND cancellation_reason IS NOT NULL AND length(btrim(cancellation_reason)) > 0)",
            name="cancellation_valid",
        ),
        CheckConstraint(
            "jsonb_typeof(contact_snapshot) = 'object' "
            "AND contact_snapshot ? 'primary' "
            "AND jsonb_typeof(contact_snapshot->'primary') = 'object'",
            name="contact_snapshot_valid",
        ),
        Index(
            OCCUPANCY_UNIQUE,
            "hall_id",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
        ),
        Index(
            "ix_banquet_bookings_hall_cleanup",
            "hall_id",
            "cleanup_until",
            postgresql_where=text("status = 'completed'"),
        ),
        Index("ix_banquet_bookings_hotel_start", "hotel_id", "start_at", "id"),
        Index("ix_banquet_bookings_hotel_created_at", "hotel_id", "created_at"),
        Index("ix_banquet_bookings_hotel_actual_end_at", "hotel_id", "actual_end_at"),
        Index("ix_banquet_bookings_hotel_cancelled_at", "hotel_id", "cancelled_at"),
        Index("ix_banquet_bookings_hotel_created_at", "hotel_id", "created_at"),
        Index("ix_banquet_bookings_hotel_actual_end_at", "hotel_id", "actual_end_at"),
        Index("ix_banquet_bookings_hotel_cancelled_at", "hotel_id", "cancelled_at"),
        Index("ix_banquet_bookings_customer_start", "customer_id", "start_at", "id"),
        Index("ix_banquet_bookings_hall_start", "hall_id", "start_at"),
        Index("ix_banquet_bookings_event_type", "event_type_id"),
        Index("ix_banquet_bookings_rate", "rate_id"),
        Index("ix_banquet_bookings_layout", "layout_id"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reference: Mapped[str] = mapped_column(String(41), unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    contact_snapshot: Mapped[dict[str, object]] = mapped_column(JSONB)
    event_type_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    event_name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(String(1000))
    operational_notes: Mapped[str | None] = mapped_column(String(1000))
    source: Mapped[str] = mapped_column(String(32))
    external_reference: Mapped[str | None] = mapped_column(String(128))
    hall_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    layout_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    allocation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    setup_minutes: Mapped[int] = mapped_column(Integer)
    cleanup_minutes: Mapped[int] = mapped_column(Integer)
    guest_count: Mapped[int] = mapped_column(Integer)
    status: Mapped[BookingState] = mapped_column(
        str_enum_type(BookingState, name="banquet_booking_state", length=16)
    )
    rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    agreed_basis: Mapped[ChargingBasis | None] = mapped_column(
        str_enum_type(ChargingBasis, name="banquet_agreed_basis", length=16)
    )
    agreed_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency_code: Mapped[str | None] = mapped_column(String(3))
    rate_effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agreed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agreed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    actual_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    actual_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    cleanup_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cleanup_conflicts: Mapped[int | None] = mapped_column(Integer)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    cancellation_reason: Mapped[str | None] = mapped_column(String(500))
