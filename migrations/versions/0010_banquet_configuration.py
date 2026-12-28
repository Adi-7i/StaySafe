"""Add banquet inventory, rate configuration and event types."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from migrations.rbac_seed import seed_permission
from sqlalchemy.dialects import postgresql

revision: str = "0010_banquet_configuration"
down_revision: str | Sequence[str] | None = "0009_phase11_ledger_audit_guard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ALL_STAFF = ("admin", "manager", "receptionist")
_ADMIN = ("admin",)
_PERMISSIONS = (
    ("halls.read", "View banquet halls and layout capacities.", _ALL_STAFF),
    ("halls.create", "Create banquet hall inventory.", _ADMIN),
    ("halls.update", "Configure banquet halls and layouts.", _ADMIN),
    ("halls.activate", "Activate banquet halls.", _ADMIN),
    ("halls.deactivate", "Deactivate banquet halls.", _ADMIN),
    ("halls.maintenance.manage", "Change current banquet hall operational condition.", _ADMIN),
    ("rates.read", "View banquet hall rate configuration.", _ALL_STAFF),
    ("rates.manage", "Configure banquet hall rates.", _ADMIN),
    ("event_types.read", "View banquet event types.", _ALL_STAFF),
    ("event_types.manage", "Configure banquet event types.", _ADMIN),
    ("history.read", "View authorized banquet configuration history.", ("admin", "manager")),
)


def upgrade() -> None:
    op.create_unique_constraint("uq_floors_id_hotel", "floors", ["id", "hotel_id"])
    op.create_unique_constraint("uq_hotels_id_currency", "hotels", ["id", "currency_code"])
    op.create_table(
        "banquet_halls",
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column("floor_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=False),
        sa.Column("max_capacity", sa.Integer(), nullable=False),
        sa.Column("floor_area_sqm", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column(
            "climate_type",
            sa.Enum("ac", "non_ac", name="banquet_climate", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column("classification", sa.String(length=80), nullable=True),
        sa.Column("facilities", postgresql.ARRAY(sa.String(length=80)), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "operational_condition",
            sa.Enum(
                "ready", "maintenance", name="banquet_hall_condition", native_enum=False, length=16
            ),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "CASE WHEN coalesce(array_ndims(facilities), 1) = 1 THEN cardinality(facilities) <= 24 AND array_position(facilities, NULL) IS NULL AND array_position(facilities, '') IS NULL ELSE false END",
            name=op.f("ck_banquet_halls_facilities_bounded"),
        ),
        sa.CheckConstraint(
            "climate_type IN ('ac', 'non_ac')", name=op.f("ck_banquet_halls_climate_valid")
        ),
        sa.CheckConstraint(
            "code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name=op.f("ck_banquet_halls_code_format")
        ),
        sa.CheckConstraint(
            "operational_condition IN ('ready', 'maintenance')",
            name=op.f("ck_banquet_halls_condition_valid"),
        ),
        sa.CheckConstraint(
            "floor_area_sqm > 0 AND floor_area_sqm < 100000000",
            name=op.f("ck_banquet_halls_floor_area_positive_finite"),
        ),
        sa.CheckConstraint(
            "length(btrim(location)) > 0", name=op.f("ck_banquet_halls_location_required")
        ),
        sa.CheckConstraint("length(btrim(name)) > 0", name=op.f("ck_banquet_halls_name_required")),
        sa.CheckConstraint("max_capacity > 0", name=op.f("ck_banquet_halls_capacity_positive")),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_halls_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["floor_id", "hotel_id"],
            ["floors.id", "floors.hotel_id"],
            name="fk_banquet_halls_floor_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name=op.f("fk_banquet_halls_hotel_id_hotels"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_halls_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_halls")),
        sa.UniqueConstraint("hotel_id", "code", name="uq_banquet_halls_hotel_code"),
        sa.UniqueConstraint("id", "hotel_id", name="uq_banquet_halls_id_hotel"),
        sa.UniqueConstraint("id", "max_capacity", name="uq_banquet_halls_id_capacity"),
    )
    op.create_index("ix_banquet_halls_floor", "banquet_halls", ["floor_id"], unique=False)
    op.create_index(
        "ix_banquet_halls_hotel_capacity",
        "banquet_halls",
        ["hotel_id", "max_capacity"],
        unique=False,
    )
    op.create_index(
        "ix_banquet_halls_hotel_name_id", "banquet_halls", ["hotel_id", "name", "id"], unique=False
    )
    op.create_table(
        "banquet_hall_layouts",
        sa.Column("hall_id", sa.Uuid(), nullable=False),
        sa.Column("hall_capacity", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("max_capacity", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "length(btrim(name)) > 0", name=op.f("ck_banquet_hall_layouts_name_required")
        ),
        sa.CheckConstraint(
            "max_capacity > 0 AND max_capacity <= hall_capacity",
            name=op.f("ck_banquet_hall_layouts_capacity_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_hall_layouts_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hall_id", "hall_capacity"],
            ["banquet_halls.id", "banquet_halls.max_capacity"],
            name="fk_banquet_layouts_hall_capacity",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_hall_layouts_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_hall_layouts")),
    )
    op.create_index(
        "ix_banquet_layouts_hall_name_id",
        "banquet_hall_layouts",
        ["hall_id", "name", "id"],
        unique=False,
    )
    op.create_index(
        "uq_banquet_layouts_hall_name",
        "banquet_hall_layouts",
        ["hall_id", sa.literal_column("lower(name)")],
        unique=True,
    )
    op.create_table(
        "banquet_hall_rates",
        sa.Column("hall_id", sa.Uuid(), nullable=False),
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column(
            "charging_basis",
            sa.Enum(
                "hourly",
                "session",
                "full_day",
                name="banquet_charging_basis",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "active_currency_code",
            sa.String(length=3),
            sa.Computed("CASE WHEN is_active THEN currency_code END", persisted=True),
            nullable=True,
        ),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "charging_basis IN ('hourly', 'session', 'full_day')",
            name=op.f("ck_banquet_hall_rates_basis_valid"),
        ),
        sa.CheckConstraint(
            "currency_code ~ '^[A-Z]{3}$'", name=op.f("ck_banquet_hall_rates_currency_format")
        ),
        sa.CheckConstraint(
            "amount >= 0 AND amount < 10000000000",
            name=op.f("ck_banquet_hall_rates_amount_non_negative_finite"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_hall_rates_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hall_id", "hotel_id"],
            ["banquet_halls.id", "banquet_halls.hotel_id"],
            name="fk_banquet_rates_hall_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id", "active_currency_code"],
            ["hotels.id", "hotels.currency_code"],
            name="fk_banquet_rates_active_property_currency",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_hall_rates_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_hall_rates")),
    )
    op.create_index(
        "ix_banquet_rates_active_currency",
        "banquet_hall_rates",
        ["hotel_id", "active_currency_code"],
        unique=False,
        postgresql_where=sa.text("active_currency_code IS NOT NULL"),
    )
    op.create_index(
        "ix_banquet_rates_hall_basis_effective",
        "banquet_hall_rates",
        ["hall_id", "charging_basis", "effective_from"],
        unique=False,
    )
    op.create_index(
        "uq_banquet_rates_active_basis",
        "banquet_hall_rates",
        ["hall_id", "charging_basis"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_table(
        "event_types",
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name=op.f("ck_event_types_code_format")
        ),
        sa.CheckConstraint("length(btrim(name)) > 0", name=op.f("ck_event_types_name_required")),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_event_types_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name=op.f("fk_event_types_hotel_id_hotels"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_event_types_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_types")),
        sa.UniqueConstraint("hotel_id", "code", name="uq_event_types_hotel_code"),
    )
    op.create_index(
        "ix_event_types_hotel_name_id", "event_types", ["hotel_id", "name", "id"], unique=False
    )

    for action, description, roles in _PERMISSIONS:
        seed_permission(f"banquet.{action}", "banquet", action, description, roles)


def downgrade() -> None:
    # A populated installation must use the reviewed recovery procedure.
    op.execute(
        """
        DO $$
        BEGIN
            LOCK TABLE banquet_hall_rates, banquet_hall_layouts, event_types, banquet_halls
                IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT FROM banquet_halls) OR EXISTS (SELECT FROM event_types) THEN
                RAISE EXCEPTION 'Banquet configuration exists. Use the reviewed recovery procedure.';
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
    op.drop_table("banquet_hall_rates")
    op.drop_table("banquet_hall_layouts")
    op.drop_table("event_types")
    op.drop_table("banquet_halls")
    op.drop_constraint("uq_hotels_id_currency", "hotels", type_="unique")
    op.drop_constraint("uq_floors_id_hotel", "floors", type_="unique")
