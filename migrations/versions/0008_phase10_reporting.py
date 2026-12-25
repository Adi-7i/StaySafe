"""Phase 10 reporting indexes and granular dashboard, search & report permissions.

Non-destructive migration adding justified B-tree indexes for reporting windows
and seeding granular Phase 10 permissions.

Revision ID: 0008_phase10_reporting
Revises: 0007_phase09_payments
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0008_phase10_reporting"
down_revision: str | Sequence[str] | None = "0007_phase09_payments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_phase10_permissions() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = true, updated_at = :now
            WHERE code = 'reports.read'
            """
        ),
        {"now": now},
    )

    new_perms = (
        (
            "dashboard.financial.read",
            "dashboard",
            "financial.read",
            "View financial summary metrics inside the dashboard.",
            ("admin", "manager"),
        ),
        (
            "search.guests",
            "search",
            "guests",
            "Search guest profiles in global search.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "search.reservations",
            "search",
            "reservations",
            "Search reservations in centralized/global search.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "search.stays",
            "search",
            "stays",
            "Search active and historical stays.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "reports.occupancy.read",
            "reports",
            "occupancy.read",
            "View occupancy reports.",
            ("admin", "manager"),
        ),
        (
            "reports.arrivals.read",
            "reports",
            "arrivals.read",
            "View daily check-in reports.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "reports.departures.read",
            "reports",
            "departures.read",
            "View daily check-out reports.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "reports.reservations.read",
            "reports",
            "reservations.read",
            "View reservation summary reports.",
            ("admin", "manager"),
        ),
        (
            "reports.collections.read",
            "reports",
            "collections.read",
            "View daily collection financial reports.",
            ("admin", "manager"),
        ),
        (
            "reports.outstanding.read",
            "reports",
            "outstanding.read",
            "View outstanding balance financial reports.",
            ("admin", "manager"),
        ),
    )

    for code, resource, action, description, role_codes in new_perms:
        perm_id = bind.execute(
            sa.text("SELECT id FROM permissions WHERE code = :code"),
            {"code": code},
        ).scalar_one_or_none()
        if perm_id is None:
            perm_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    """
                    INSERT INTO permissions
                        (id, code, resource, action, description, is_implemented, created_at, updated_at)
                    VALUES
                        (:id, :code, :resource, :action, :description, true, :now, :now)
                    """
                ),
                {
                    "id": perm_id,
                    "code": code,
                    "resource": resource,
                    "action": action,
                    "description": description,
                    "now": now,
                },
            )
        for role_code in role_codes:
            role_id = bind.execute(
                sa.text("SELECT id FROM roles WHERE code = :code"),
                {"code": role_code},
            ).scalar_one_or_none()
            if role_id is not None:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO role_permissions (role_id, permission_id, created_at)
                        VALUES (:role_id, :perm_id, :now)
                        ON CONFLICT (role_id, permission_id) DO NOTHING
                        """
                    ),
                    {"role_id": role_id, "perm_id": perm_id, "now": now},
                )


def upgrade() -> None:
    op.create_index("ix_bookings_created_at", "bookings", ["created_at"])
    op.create_index("ix_stays_actual_check_in_at", "stays", ["actual_check_in_at"])
    op.create_index("ix_stays_actual_check_out_at", "stays", ["actual_check_out_at"])
    _seed_phase10_permissions()


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM permissions
            WHERE code IN (
                'dashboard.financial.read',
                'search.guests',
                'search.reservations',
                'search.stays',
                'reports.occupancy.read',
                'reports.arrivals.read',
                'reports.departures.read',
                'reports.reservations.read',
                'reports.collections.read',
                'reports.outstanding.read'
            )
            """
        )
    )
    bind.execute(
        sa.text("UPDATE permissions SET is_implemented = false WHERE code = 'reports.read'")
    )
    op.drop_index("ix_stays_actual_check_out_at", table_name="stays")
    op.drop_index("ix_stays_actual_check_in_at", table_name="stays")
    op.drop_index("ix_bookings_created_at", table_name="bookings")
