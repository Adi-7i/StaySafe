"""Banquet reservation ownership and the shared PostgreSQL scheduling invariant."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSTZRANGE, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column

from stayeasy.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_type
from stayeasy.modules.banquet.models import StaffAttributionMixin

ALLOCATION_EXCLUSION = "ex_banquet_allocations_hall_blocking"
RESERVATION_BLOCK_UNIQUE = "uq_banquet_allocations_reservation_blocking"
RESERVATION_AUDIT_TARGET = "banquet_allocation"
MAINTENANCE_AUDIT_TARGET = "banquet_maintenance"


class AllocationCategory(StrEnum):
    RESERVATION = "reservation"
    MAINTENANCE = "maintenance"


class BanquetReservation(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    """Property-scoped owner that B04 will extend with booking data and lifecycle."""

    __tablename__ = "banquet_reservations"
    __table_args__ = (
        UniqueConstraint("id", "hotel_id", name="uq_banquet_reservations_id_hotel"),
        Index("ix_banquet_reservations_hotel", "hotel_id"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("hotels.id", ondelete="RESTRICT"))


class BanquetAllocation(Base, UUIDPrimaryKeyMixin, TimestampMixin, StaffAttributionMixin):
    __tablename__ = "banquet_allocations"
    __table_args__ = (
        UniqueConstraint(
            "id", "reservation_id", "hall_id", name="uq_banquet_allocation_owner_hall"
        ),
        ForeignKeyConstraint(
            ["hall_id", "hotel_id"],
            ["banquet_halls.id", "banquet_halls.hotel_id"],
            name="fk_banquet_allocations_hall_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["reservation_id", "hotel_id"],
            ["banquet_reservations.id", "banquet_reservations.hotel_id"],
            name="fk_banquet_allocations_reservation_property",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["layout_id", "hall_id"],
            ["banquet_hall_layouts.id", "banquet_hall_layouts.hall_id"],
            name="fk_banquet_allocations_layout_hall",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "isfinite(start_at) AND isfinite(end_at) AND end_at > start_at",
            name="schedule_valid",
        ),
        CheckConstraint(
            "setup_minutes BETWEEN 0 AND 10080 AND cleanup_minutes BETWEEN 0 AND 10080",
            name="buffers_valid",
        ),
        CheckConstraint(
            "(category = 'reservation' AND reservation_id IS NOT NULL "
            "AND guest_count IS NOT NULL AND guest_count > 0 "
            "AND maintenance_reason IS NULL AND maintenance_note IS NULL) OR "
            "(category = 'maintenance' AND reservation_id IS NULL AND guest_count IS NULL "
            "AND layout_id IS NULL AND setup_minutes = 0 AND cleanup_minutes = 0 "
            "AND maintenance_reason IS NOT NULL AND length(btrim(maintenance_reason)) > 0)",
            name="ownership_valid",
        ),
        CheckConstraint(
            "(released_at IS NULL AND released_by_id IS NULL AND release_reason IS NULL) OR "
            "(released_at IS NOT NULL AND isfinite(released_at) AND released_at >= created_at "
            "AND released_by_id IS NOT NULL AND release_reason IS NOT NULL "
            "AND length(btrim(release_reason)) > 0)",
            name="release_valid",
        ),
        ExcludeConstraint(
            ("hall_id", "="),
            ("effective_range", "&&"),
            name=ALLOCATION_EXCLUSION,
            using="gist",
            ops={"hall_id": "gist_uuid_ops"},
            where=text("released_at IS NULL"),
        ),
        Index("ix_banquet_allocations_reservation", "reservation_id"),
        Index(
            RESERVATION_BLOCK_UNIQUE,
            "reservation_id",
            unique=True,
            postgresql_where=text("reservation_id IS NOT NULL AND released_at IS NULL"),
        ),
        Index(
            "ix_banquet_allocations_hall_effective_id",
            "hall_id",
            func.lower(text("effective_range")),
            "id",
        ),
        Index("ix_banquet_allocations_layout", "layout_id"),
    )

    hotel_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    hall_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    layout_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    guest_count: Mapped[int | None] = mapped_column(Integer)
    category: Mapped[AllocationCategory] = mapped_column(
        str_enum_type(AllocationCategory, name="banquet_allocation_category", length=16)
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    setup_minutes: Mapped[int] = mapped_column(Integer, default=0)
    cleanup_minutes: Mapped[int] = mapped_column(Integer, default=0)
    # Arithmetic on UTC wall time is immutable and treats buffers as elapsed minutes.
    effective_range: Mapped[Range[datetime]] = mapped_column(
        TSTZRANGE,
        Computed(
            "tstzrange("
            "((start_at AT TIME ZONE 'UTC') - make_interval(mins => setup_minutes)) "
            "AT TIME ZONE 'UTC', "
            "((end_at AT TIME ZONE 'UTC') + make_interval(mins => cleanup_minutes)) "
            "AT TIME ZONE 'UTC', '[)')",
            persisted=True,
        ),
    )
    maintenance_reason: Mapped[str | None] = mapped_column(String(500))
    maintenance_note: Mapped[str | None] = mapped_column(String(1000))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    release_reason: Mapped[str | None] = mapped_column(String(500))

    @property
    def is_blocking(self) -> bool:
        return self.released_at is None
