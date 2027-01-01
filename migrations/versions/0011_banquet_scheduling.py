"""Add property-scoped banquet scheduling and authoritative PostgreSQL overlap protection."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from migrations.rbac_seed import seed_permission
from sqlalchemy.dialects import postgresql

revision: str = "0011_banquet_scheduling"
down_revision: str | Sequence[str] | None = "0010_banquet_configuration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ALL_STAFF = ("admin", "manager", "receptionist")
_MANAGEMENT = ("admin", "manager")
_PERMISSIONS = (
    ("availability.read", "Search banquet hall availability.", _ALL_STAFF),
    ("allocations.read", "View blocked banquet hall intervals.", _ALL_STAFF),
    ("maintenance.read", "View dated banquet maintenance blocks.", _MANAGEMENT),
    ("maintenance.manage", "Create, change and release dated maintenance.", ("admin",)),
    ("allocation_history.read", "View authorized banquet scheduling history.", _MANAGEMENT),
)


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_banquet_layouts_id_hall", "banquet_hall_layouts", ["id", "hall_id"]
    )
    op.create_table(
        "banquet_reservations",
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_reservations_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name=op.f("fk_banquet_reservations_hotel_id_hotels"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_reservations_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_reservations")),
        sa.UniqueConstraint("id", "hotel_id", name="uq_banquet_reservations_id_hotel"),
    )
    op.create_index(
        "ix_banquet_reservations_hotel", "banquet_reservations", ["hotel_id"], unique=False
    )
    op.create_table(
        "banquet_allocations",
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column("hall_id", sa.Uuid(), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=True),
        sa.Column("layout_id", sa.Uuid(), nullable=True),
        sa.Column("guest_count", sa.Integer(), nullable=True),
        sa.Column(
            "category",
            sa.Enum(
                "reservation",
                "maintenance",
                name="banquet_allocation_category",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("setup_minutes", sa.Integer(), nullable=False),
        sa.Column("cleanup_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "effective_range",
            postgresql.TSTZRANGE(),
            sa.Computed(
                "tstzrange(((start_at AT TIME ZONE 'UTC') - make_interval(mins => setup_minutes)) AT TIME ZONE 'UTC', ((end_at AT TIME ZONE 'UTC') + make_interval(mins => cleanup_minutes)) AT TIME ZONE 'UTC', '[)')",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("maintenance_reason", sa.String(length=500), nullable=True),
        sa.Column("maintenance_note", sa.String(length=1000), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_by_id", sa.Uuid(), nullable=True),
        sa.Column("release_reason", sa.String(length=500), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(category = 'reservation' AND reservation_id IS NOT NULL AND guest_count IS NOT NULL AND guest_count > 0 AND maintenance_reason IS NULL AND maintenance_note IS NULL) OR (category = 'maintenance' AND reservation_id IS NULL AND guest_count IS NULL AND layout_id IS NULL AND setup_minutes = 0 AND cleanup_minutes = 0 AND maintenance_reason IS NOT NULL AND length(btrim(maintenance_reason)) > 0)",
            name=op.f("ck_banquet_allocations_ownership_valid"),
        ),
        sa.CheckConstraint(
            "(released_at IS NULL AND released_by_id IS NULL AND release_reason IS NULL) OR (released_at IS NOT NULL AND isfinite(released_at) AND released_at >= created_at AND released_by_id IS NOT NULL AND release_reason IS NOT NULL AND length(btrim(release_reason)) > 0)",
            name=op.f("ck_banquet_allocations_release_valid"),
        ),
        sa.CheckConstraint(
            "isfinite(start_at) AND isfinite(end_at) AND end_at > start_at",
            name=op.f("ck_banquet_allocations_schedule_valid"),
        ),
        sa.CheckConstraint(
            "setup_minutes BETWEEN 0 AND 10080 AND cleanup_minutes BETWEEN 0 AND 10080",
            name=op.f("ck_banquet_allocations_buffers_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_allocations_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hall_id", "hotel_id"],
            ["banquet_halls.id", "banquet_halls.hotel_id"],
            name="fk_banquet_allocations_hall_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["layout_id", "hall_id"],
            ["banquet_hall_layouts.id", "banquet_hall_layouts.hall_id"],
            name="fk_banquet_allocations_layout_hall",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["released_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_allocations_released_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id", "hotel_id"],
            ["banquet_reservations.id", "banquet_reservations.hotel_id"],
            name="fk_banquet_allocations_reservation_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_allocations_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_allocations")),
    )
    op.create_index(
        "ix_banquet_allocations_hall_effective_id",
        "banquet_allocations",
        ["hall_id", sa.literal_column("lower(effective_range)"), "id"],
        unique=False,
    )
    op.create_index(
        "ix_banquet_allocations_layout", "banquet_allocations", ["layout_id"], unique=False
    )
    op.create_index(
        "ix_banquet_allocations_reservation",
        "banquet_allocations",
        ["reservation_id"],
        unique=False,
    )
    op.create_index(
        "uq_banquet_allocations_reservation_blocking",
        "banquet_allocations",
        ["reservation_id"],
        unique=True,
        postgresql_where=sa.text("reservation_id IS NOT NULL AND released_at IS NULL"),
    )

    # Resolve the installed operator class without adding its schema to search_path.
    op.execute(
        """
        DO $migration$
        DECLARE extension_schema text;
        BEGIN
            SELECT ns.nspname INTO extension_schema
            FROM pg_catalog.pg_extension AS ext
            JOIN pg_catalog.pg_namespace AS ns ON ns.oid = ext.extnamespace
            WHERE ext.extname = 'btree_gist';

            IF extension_schema IS NULL THEN
                RAISE EXCEPTION 'Banquet scheduling requires the existing btree_gist extension';
            END IF;
            IF NOT pg_catalog.has_schema_privilege(extension_schema, 'USAGE') THEN
                RAISE EXCEPTION 'The migration identity needs USAGE on the btree_gist schema';
            END IF;

            EXECUTE pg_catalog.format(
                'ALTER TABLE banquet_allocations
                 ADD CONSTRAINT ex_banquet_allocations_hall_blocking
                 EXCLUDE USING gist (hall_id %I.gist_uuid_ops WITH =, effective_range WITH &&)
                 WHERE (released_at IS NULL)',
                extension_schema
            );
        END;
        $migration$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION protect_banquet_allocation_update() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.released_at IS NOT NULL
                OR NEW.id IS DISTINCT FROM OLD.id
                OR NEW.category IS DISTINCT FROM OLD.category
                OR NEW.hotel_id IS DISTINCT FROM OLD.hotel_id
                OR NEW.reservation_id IS DISTINCT FROM OLD.reservation_id
                OR NEW.created_at IS DISTINCT FROM OLD.created_at
                OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
            THEN
                RAISE EXCEPTION 'Banquet allocation ownership and released rows are immutable'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        "CREATE TRIGGER protect_banquet_allocation_update BEFORE UPDATE ON banquet_allocations "
        "FOR EACH ROW EXECUTE FUNCTION protect_banquet_allocation_update()"
    )
    op.execute(
        "CREATE TRIGGER retain_banquet_allocations BEFORE DELETE OR TRUNCATE ON banquet_allocations "
        "FOR EACH STATEMENT EXECUTE FUNCTION reject_append_only_mutation()"
    )
    for action, description, roles in _PERMISSIONS:
        seed_permission(f"banquet.{action}", "banquet", action, description, roles)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            LOCK TABLE banquet_reservations, banquet_allocations IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT FROM banquet_reservations)
                OR EXISTS (SELECT FROM banquet_allocations)
            THEN
                RAISE EXCEPTION 'Banquet scheduling data exists. Use the reviewed recovery procedure.';
            END IF;
        END;
        $$;
        """
    )
    for action, _, _ in _PERMISSIONS:
        op.execute(
            sa.text("DELETE FROM permissions WHERE code = :code").bindparams(
                code=f"banquet.{action}"
            )
        )
    op.drop_table("banquet_allocations")
    op.drop_table("banquet_reservations")
    op.execute("DROP FUNCTION protect_banquet_allocation_update()")
    op.drop_constraint("uq_banquet_layouts_id_hall", "banquet_hall_layouts", type_="unique")
