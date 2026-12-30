"""Banquet operating hours, reporting indexes and least-privilege permissions."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from migrations.rbac_seed import seed_permission

revision: str = "0014_banquet_reporting"
down_revision: str | Sequence[str] | None = "0013_banquet_financials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ALL_STAFF = ("admin", "manager", "receptionist")
_MANAGEMENT = ("admin", "manager")
_ADMIN = ("admin",)
_PERMISSIONS = (
    ("banquet.calendar.read", "Read banquet calendar and hall schedules.", _ALL_STAFF),
    ("banquet.dashboard.read", "Read banquet operational dashboard.", _MANAGEMENT),
    ("banquet.search.read", "Search banquet bookings.", _ALL_STAFF),
    ("banquet.dashboard.financial.read", "Read banquet financial dashboard.", _MANAGEMENT),
    ("banquet.reports.bookings.read", "Read banquet booking reports.", _MANAGEMENT),
    ("banquet.reports.utilisation.read", "Read banquet utilisation reports.", _MANAGEMENT),
    ("banquet.reports.collections.read", "Read banquet collections reports.", _MANAGEMENT),
    ("banquet.reports.outstanding.read", "Read banquet outstanding balance reports.", _MANAGEMENT),
    ("dashboard.combined.read", "Read the combined hotel dashboard.", _ADMIN),
)
_BOOKING_CLOCKS = ("created_at", "actual_end_at", "cancelled_at")


def upgrade() -> None:
    op.add_column(
        "banquet_halls",
        sa.Column("operating_open_minute", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "banquet_halls",
        sa.Column(
            "operating_duration_minutes", sa.Integer(), nullable=False, server_default="1440"
        ),
    )
    op.add_column(
        "banquet_halls",
        sa.Column(
            "operating_hours_since",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_check_constraint(
        "operating_hours_valid",
        "banquet_halls",
        "operating_open_minute >= 0 AND operating_open_minute < 1440 "
        "AND operating_duration_minutes BETWEEN 1 AND 1440",
    )
    for column in _BOOKING_CLOCKS:
        op.create_index(
            f"ix_banquet_bookings_hotel_{column}", "banquet_bookings", ["hotel_id", column]
        )
    op.create_index(
        "ix_banquet_entries_collection_time",
        "banquet_financial_entries",
        ["occurred_at", "id"],
        postgresql_where=sa.text("kind IN ('payment','refund','reversal')"),
    )
    for code, description, roles in _PERMISSIONS:
        resource, action = code.split(".", 1)
        seed_permission(code, resource, action, description, roles)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            LOCK TABLE banquet_halls IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (
                SELECT FROM banquet_halls
                WHERE operating_open_minute <> 0 OR operating_duration_minutes <> 1440
            ) THEN
                RAISE EXCEPTION 'Review configured banquet hours before downgrading reporting.';
            END IF;
        END;
        $$;
        """
    )
    for code, _, _ in _PERMISSIONS:
        op.execute(sa.text("DELETE FROM permissions WHERE code = :code").bindparams(code=code))
    op.drop_index("ix_banquet_entries_collection_time", table_name="banquet_financial_entries")
    for column in _BOOKING_CLOCKS:
        op.drop_index(f"ix_banquet_bookings_hotel_{column}", table_name="banquet_bookings")
    op.drop_constraint("operating_hours_valid", "banquet_halls", type_="check")
    for column in ("operating_hours_since", "operating_duration_minutes", "operating_open_minute"):
        op.drop_column("banquet_halls", column)
