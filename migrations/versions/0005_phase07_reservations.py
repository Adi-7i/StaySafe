"""Phase 07 reservation metadata: currency snapshot, source tracking, confirmation/cancel actors.

Non-destructive migration preserving existing bookings, room_allocations, and the
PostgreSQL GiST exclusion constraint ``ex_room_allocations_no_active_overlap``.

Revision ID: 0005_phase07_reservations
Revises: 0004_phase06_guests
Create Date: 2026-12-25
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0005_phase07_reservations"
down_revision: str | Sequence[str] | None = "0004_phase06_guests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "bookings",
        sa.Column("currency_code", sa.String(length=3), nullable=False, server_default="INR"),
    )
    op.add_column(
        "bookings",
        sa.Column("external_reference", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("confirmed_by_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("cancelled_by_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_check_constraint(
        "booking_currency_iso3",
        "bookings",
        "currency_code ~ '^[A-Z]{3}$'",
    )
    op.create_foreign_key(
        "fk_bookings_confirmed_by_id_staff_users",
        "bookings",
        "staff_users",
        ["confirmed_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_bookings_cancelled_by_id_staff_users",
        "bookings",
        "staff_users",
        ["cancelled_by_id"],
        ["id"],
        ondelete="SET NULL",
    )

    now = datetime.now(UTC)
    op.get_bind().execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = true, updated_at = :now
            WHERE code IN (
                'bookings.read',
                'bookings.create',
                'bookings.manage',
                'bookings.cancel',
                'bookings.override_rate'
            )
            """
        ),
        {"now": now},
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = false
            WHERE code IN (
                'bookings.read',
                'bookings.create',
                'bookings.manage',
                'bookings.cancel',
                'bookings.override_rate'
            )
            """
        )
    )
    op.drop_constraint("fk_bookings_cancelled_by_id_staff_users", "bookings", type_="foreignkey")
    op.drop_constraint("fk_bookings_confirmed_by_id_staff_users", "bookings", type_="foreignkey")
    op.drop_constraint("ck_bookings_booking_currency_iso3", "bookings", type_="check")
    op.drop_column("bookings", "cancelled_by_id")
    op.drop_column("bookings", "confirmed_by_id")
    op.drop_column("bookings", "confirmed_at")
    op.drop_column("bookings", "external_reference")
    op.drop_column("bookings", "currency_code")
