"""Phase 08 stay room assignments, DB occupancy guards, and stay permissions.

Non-destructive migration preserving all existing bookings, allocations, and
Phase 07 GiST exclusion constraint ``ex_room_allocations_no_active_overlap``.

Revision ID: 0006_phase08_stays
Revises: 0005_phase07_reservations
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0006_phase08_stays"
down_revision: str | Sequence[str] | None = "0005_phase07_reservations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_phase08_permissions() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = true, updated_at = :now
            WHERE code IN (
                'stays.check_in',
                'stays.check_out',
                'stays.extend',
                'stays.room_change',
                'stays.force_check_out',
                'dashboard.read'
            )
            """
        ),
        {"now": now},
    )

    new_perms = (
        (
            "stays.read",
            "stays",
            "read",
            "View stays and active room assignments.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "stays.occupancy.read",
            "stays",
            "occupancy.read",
            "View arrivals, departures, in-house guests, and live occupancy.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "stays.history.read",
            "stays",
            "history.read",
            "View stay lifecycle history and room assignment trail.",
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
    op.add_column("stays", sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=True))
    op.execute(
        """
        UPDATE stays s
        SET hotel_id = b.hotel_id
        FROM bookings b
        WHERE b.id = s.booking_id AND s.hotel_id IS NULL
        """
    )
    op.alter_column("stays", "hotel_id", nullable=False)
    op.create_foreign_key(
        "fk_stays_hotel_id_hotels",
        "stays",
        "hotels",
        ["hotel_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_stays_hotel_id", "stays", ["hotel_id"])
    op.create_check_constraint(
        "stay_valid_times",
        "stays",
        "actual_check_out_at IS NULL OR actual_check_out_at >= actual_check_in_at",
    )
    op.create_check_constraint(
        "stay_completed_timestamp",
        "stays",
        "status = 'active' OR actual_check_out_at IS NOT NULL",
    )

    op.create_table(
        "stay_room_assignments",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("stay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("room_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("allocation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "transferred",
                "ended",
                name="stay_assignment_status",
                native_enum=False,
                length=24,
            ),
            nullable=False,
            server_default="active",
        ),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("ended_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("change_reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= assigned_at",
            name="stay_assignment_valid_times",
        ),
        sa.CheckConstraint(
            "status = 'active' OR ended_at IS NOT NULL",
            name="stay_assignment_ended_timestamp",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name="fk_stay_room_assignments_hotel_id_hotels",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["stay_id"],
            ["stays.id"],
            name="fk_stay_room_assignments_stay_id_stays",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name="fk_stay_room_assignments_room_id_rooms",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["allocation_id"],
            ["room_allocations.id"],
            name="fk_stay_room_assignments_allocation_id_room_allocations",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_id"],
            ["staff_users.id"],
            name="fk_stay_room_assignments_assigned_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["ended_by_id"],
            ["staff_users.id"],
            name="fk_stay_room_assignments_ended_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stay_room_assignments"),
    )
    op.create_index(
        "ix_stay_room_assignments_hotel_id",
        "stay_room_assignments",
        ["hotel_id"],
    )
    op.create_index(
        "ix_stay_room_assignments_stay_id",
        "stay_room_assignments",
        ["stay_id"],
    )
    op.create_index(
        "ix_stay_room_assignments_room_id",
        "stay_room_assignments",
        ["room_id"],
    )
    op.create_index(
        "ix_stay_room_assignments_allocation_id",
        "stay_room_assignments",
        ["allocation_id"],
    )
    op.create_index(
        "ix_stay_room_assignments_status",
        "stay_room_assignments",
        ["status"],
    )
    op.create_index(
        "ix_stay_room_assignments_stay_assigned",
        "stay_room_assignments",
        ["stay_id", "assigned_at"],
    )
    op.create_index(
        "uq_stay_room_assignments_active_room",
        "stay_room_assignments",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "uq_stay_room_assignments_active_stay",
        "stay_room_assignments",
        ["stay_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    # Backfill active room assignments for any pre-existing active stays (no-op if empty).
    op.execute(
        """
        INSERT INTO stay_room_assignments (
            id, hotel_id, stay_id, room_id, allocation_id, status,
            assigned_at, assigned_by_id, created_at, updated_at
        )
        SELECT
            gen_random_uuid(),
            s.hotel_id,
            s.id,
            ra.room_id,
            ra.id,
            'active',
            s.actual_check_in_at,
            s.checked_in_by_id,
            s.created_at,
            s.updated_at
        FROM stays s
        JOIN room_allocations ra
          ON ra.booking_id = s.booking_id
         AND ra.status = 'occupied'
        WHERE s.status = 'active'
        ON CONFLICT DO NOTHING
        """
    )

    _seed_phase08_permissions()


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM permissions
            WHERE code IN ('stays.read', 'stays.occupancy.read', 'stays.history.read')
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = false
            WHERE code IN (
                'stays.check_in',
                'stays.check_out',
                'stays.extend',
                'stays.room_change',
                'stays.force_check_out',
                'dashboard.read'
            )
            """
        )
    )
    op.drop_index("uq_stay_room_assignments_active_stay", table_name="stay_room_assignments")
    op.drop_index("uq_stay_room_assignments_active_room", table_name="stay_room_assignments")
    op.drop_index("ix_stay_room_assignments_stay_assigned", table_name="stay_room_assignments")
    op.drop_index("ix_stay_room_assignments_status", table_name="stay_room_assignments")
    op.drop_index("ix_stay_room_assignments_allocation_id", table_name="stay_room_assignments")
    op.drop_index("ix_stay_room_assignments_room_id", table_name="stay_room_assignments")
    op.drop_index("ix_stay_room_assignments_stay_id", table_name="stay_room_assignments")
    op.drop_index("ix_stay_room_assignments_hotel_id", table_name="stay_room_assignments")
    op.drop_table("stay_room_assignments")
    op.drop_constraint("ck_stays_stay_completed_timestamp", "stays", type_="check")
    op.drop_constraint("ck_stays_stay_valid_times", "stays", type_="check")
    op.drop_index("ix_stays_hotel_id", table_name="stays")
    op.drop_constraint("fk_stays_hotel_id_hotels", "stays", type_="foreignkey")
    op.drop_column("stays", "hotel_id")
