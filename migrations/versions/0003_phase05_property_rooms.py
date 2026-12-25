"""Phase 05 property address fields, floor metadata, climate_type, room history.

Non-destructive migration preserving all Phase 01-04 tables and records.
Adds granular permissions ``rooms.rates_manage`` and ``rooms.history_read`` and
marks Phase 05 permissions as implemented.

Revision ID: 0003_phase05_property_rooms
Revises: 0002_phase04_auth_rbac
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0003_phase05_property_rooms"
down_revision: str | Sequence[str] | None = "0002_phase04_auth_rbac"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_phase05_permissions() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    # Mark implemented Phase 05 permissions
    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = true, updated_at = :now
            WHERE code IN ('hotel.manage', 'rooms.read', 'rooms.manage', 'rooms.state_update')
            """
        ),
        {"now": now},
    )

    new_perms = (
        (
            "rooms.rates_manage",
            "rooms",
            "rates_manage",
            "Configure room type base rates & room overrides.",
            ("admin",),
        ),
        (
            "rooms.history_read",
            "rooms",
            "history_read",
            "View room configuration and condition history.",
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
    op.add_column("hotels", sa.Column("city", sa.String(length=100), nullable=True))
    op.add_column("hotels", sa.Column("state", sa.String(length=100), nullable=True))
    op.add_column("hotels", sa.Column("country", sa.String(length=100), nullable=True))
    op.add_column("hotels", sa.Column("postal_code", sa.String(length=24), nullable=True))

    op.add_column(
        "floors",
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("floors", sa.Column("description", sa.Text(), nullable=True))
    op.create_index("ix_floors_display_order", "floors", ["display_order", "floor_number"])

    op.add_column(
        "room_types",
        sa.Column(
            "climate_type",
            sa.Enum("ac", "non_ac", name="climate_type", native_enum=False, length=16),
            nullable=False,
            server_default="non_ac",
        ),
    )

    op.add_column(
        "rooms",
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "rooms",
        sa.Column("deactivated_by_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column("rooms", sa.Column("deactivation_reason", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_rooms_deactivated_by_id_staff_users",
        "rooms",
        "staff_users",
        ["deactivated_by_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "room_operational_condition_history",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("room_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "from_condition",
            sa.Enum(
                "ready",
                "cleaning",
                "maintenance",
                name="operational_state",
                native_enum=False,
                length=24,
            ),
            nullable=False,
        ),
        sa.Column(
            "to_condition",
            sa.Enum(
                "ready",
                "cleaning",
                "maintenance",
                name="operational_state",
                native_enum=False,
                length=24,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("changed_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name="fk_room_operational_condition_history_room_id_rooms",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_id"],
            ["staff_users.id"],
            name="fk_room_operational_condition_history_changed_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_room_operational_condition_history"),
    )
    op.create_index(
        "ix_room_operational_condition_history_room_id",
        "room_operational_condition_history",
        ["room_id"],
    )
    op.create_index(
        "ix_room_op_cond_hist_room_time",
        "room_operational_condition_history",
        ["room_id", "occurred_at"],
    )

    _seed_phase05_permissions()


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM permissions WHERE code IN ('rooms.rates_manage', 'rooms.history_read')"
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = false
            WHERE code IN ('hotel.manage', 'rooms.read', 'rooms.manage', 'rooms.state_update')
            """
        )
    )

    op.drop_table("room_operational_condition_history")
    op.drop_constraint("fk_rooms_deactivated_by_id_staff_users", "rooms", type_="foreignkey")
    op.drop_column("rooms", "deactivation_reason")
    op.drop_column("rooms", "deactivated_by_id")
    op.drop_column("rooms", "deactivated_at")
    op.drop_column("room_types", "climate_type")
    op.drop_index("ix_floors_display_order", table_name="floors")
    op.drop_column("floors", "description")
    op.drop_column("floors", "display_order")
    op.drop_column("hotels", "postal_code")
    op.drop_column("hotels", "country")
    op.drop_column("hotels", "state")
    op.drop_column("hotels", "city")
