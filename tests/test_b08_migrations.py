"""Rehearse online migrations on guarded PostgreSQL schemas with synthetic history."""

import json
from argparse import Namespace
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise
from time import perf_counter
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg import Cursor
from psycopg.errors import DivisionByZero
from sqlalchemy import Connection, event, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from tests.postgres_schema import APP_DATABASE_URL, MIGRATION_DATABASE_URL, isolated_postgres

from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    PaymentMethod,
    PaymentType,
    StaffRole,
)
from stayeasy.db_models import Base
from stayeasy.modules.accounts.models import Role, StaffRoleAssignment, StaffUser
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.bookings.models import Booking, RoomAllocation, Stay, StayRoomAssignment
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.hotel.models import Floor, Hotel, Room, RoomType
from stayeasy.modules.payments.models import Payment

pytestmark = pytest.mark.postgres

ORDINARY = "0008_phase10_reporting"
V10 = "0009_phase11_ledger_audit_guard"
HEAD = "0014_banquet_reporting"
LEGACY_TABLES = (
    "staff_users",
    "staff_roles",
    "roles",
    "hotels",
    "floors",
    "room_types",
    "rooms",
    "guests",
    "bookings",
    "room_allocations",
    "stays",
    "stay_room_assignments",
    "payments",
    "financial_adjustments",
    "audit_logs",
)


def _config(connection: Connection) -> Config:
    database, schema, oid = connection.execute(
        text(
            "SELECT current_database(), nspname, oid FROM pg_namespace "
            "WHERE nspname=current_schema()"
        )
    ).one()
    config = Config("alembic.ini", cmd_opts=Namespace(x=["target=test"]))
    config.attributes.update(
        connection=connection,
        version_table_schema=schema,
        test_database=database,
        test_schema_oid=oid,
    )
    return config


def _snapshot(connection: Connection, tables: tuple[str, ...]) -> dict[str, object]:
    quote = connection.dialect.identifier_preparer.quote_identifier
    rows = connection.exec_driver_sql(
        " UNION ALL ".join(
            f"SELECT '{name}', "  # noqa: S608
            "COALESCE(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)), '[]'::jsonb) "
            f"FROM {quote(name)} t"
            for name in tables  # Internal table names from fixed fixtures or ORM metadata.
        )
    )
    return dict(rows.all())


def _seed_room_history(connection: Connection) -> None:
    at = datetime(2030, 1, 1, 7, tzinfo=UTC)
    with Session(connection) as session:
        hotel = Hotel(name="Rehearsal Hotel", code="B08", timezone="Asia/Kolkata")
        actor = StaffUser(
            email="rehearsal@example.invalid",
            full_name="Synthetic Rehearsal",
            password_hash="disabled-fixture-value",
            role=StaffRole.ADMIN,
        )
        session.add_all([hotel, actor])
        session.flush()
        role = session.scalars(select(Role).where(Role.code == StaffRole.ADMIN)).one()
        floor = Floor(hotel_id=hotel.id, floor_number=1, name="First")
        room_type = RoomType(
            hotel_id=hotel.id,
            code="STD",
            name="Standard",
            max_occupancy=2,
            base_rate=Decimal("180.50"),
        )
        guest = Guest(
            hotel_id=hotel.id, full_name="Rehearsal Guest", normalized_name="rehearsal guest"
        )
        session.add_all(
            [
                floor,
                room_type,
                guest,
                StaffRoleAssignment(staff_user_id=actor.id, role_id=role.id, assigned_at=at),
            ]
        )
        session.flush()
        room = Room(
            hotel_id=hotel.id, floor_id=floor.id, room_type_id=room_type.id, room_number="101"
        )
        booking = Booking(
            hotel_id=hotel.id,
            primary_guest_id=guest.id,
            booking_reference="B08-LEGACY-01",
            source=BookingSource.ADVANCE,
            status=BookingStatus.CHECKED_IN,
            check_in_date=at.date(),
            check_out_date=at.replace(day=3).date(),
            guest_count=1,
            agreed_nightly_rate=Decimal("180.50"),
            expected_amount=Decimal("361.00"),
        )
        session.add_all([room, booking])
        session.flush()
        allocation = RoomAllocation(
            booking_id=booking.id,
            room_id=room.id,
            start_date=booking.check_in_date,
            end_date=booking.check_out_date,
            status=AllocationStatus.OCCUPIED,
            agreed_nightly_rate=booking.agreed_nightly_rate,
        )
        stay = Stay(
            hotel_id=hotel.id,
            booking_id=booking.id,
            actual_check_in_at=at,
            checked_in_by_id=actor.id,
        )
        session.add_all([allocation, stay])
        session.flush()
        session.add_all(
            [
                StayRoomAssignment(
                    hotel_id=hotel.id,
                    stay_id=stay.id,
                    room_id=room.id,
                    allocation_id=allocation.id,
                    assigned_at=at,
                    assigned_by_id=actor.id,
                ),
                Payment(
                    receipt_reference="B08-LEGACY-RECEIPT",
                    hotel_id=hotel.id,
                    booking_id=booking.id,
                    payment_type=PaymentType.PAYMENT,
                    method=PaymentMethod.CASH,
                    amount=Decimal("100.25"),
                    recorded_by_id=actor.id,
                ),
                AuditLog(
                    actor_id=actor.id,
                    action="stay.checked_in",
                    target_type="stay",
                    target_id=str(stay.id),
                    occurred_at=at,
                ),
            ]
        )
        session.commit()


def _verify_head(connection: Connection) -> None:
    assert connection.scalars(text("SELECT version_num FROM alembic_version")).all() == [HEAD]
    inspector = inspect(connection)
    tables = sorted(Base.metadata.tables)
    assert set(inspector.get_table_names()) == set(tables) | {"alembic_version"}
    columns = inspector.get_multi_columns(filter_names=tables)
    for table in Base.metadata.sorted_tables:
        live = {column["name"]: column for column in columns[None, table.name]}
        assert set(live) == set(table.columns.keys()), table.name
        for column in table.columns:
            actual = live[column.name]
            assert actual["nullable"] == column.nullable, f"{table.name}.{column.name}"
            assert actual["type"].compile(connection.dialect) == column.type.compile(
                connection.dialect
            ), f"{table.name}.{column.name}"
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM pg_constraint "
                "WHERE connamespace=current_schema()::regnamespace "
                "AND (NOT convalidated OR (contype='f' AND confrelid NOT IN "
                "(SELECT oid FROM pg_class WHERE relnamespace=current_schema()::regnamespace)))"
            )
        )
        == 0
    )
    exclusions = set(
        connection.scalars(
            text(
                "SELECT conname FROM pg_constraint "
                "WHERE connamespace=current_schema()::regnamespace "
                "AND contype='x'"
            )
        )
    )
    assert exclusions == {
        "ex_room_allocations_no_active_overlap",
        "ex_banquet_allocations_hall_blocking",
    }
    hall_columns = {column["name"]: column for column in columns[None, "banquet_halls"]}
    assert hall_columns["operating_open_minute"]["default"] == "0"
    assert hall_columns["operating_duration_minutes"]["default"] == "1440"
    assert hall_columns["operating_hours_since"]["default"] == "now()"
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid "
                "WHERE c.relnamespace=current_schema()::regnamespace "
                "AND (NOT i.indisvalid OR NOT i.indisready)"
            )
        )
        == 0
    )
    trigger_tables = set(
        connection.scalars(
            text(
                "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
                "WHERE c.relnamespace=current_schema()::regnamespace AND NOT t.tgisinternal "
                "AND t.tgname='protect_append_only_records' AND t.tgenabled='O'"
            )
        )
    )
    assert trigger_tables == {
        "payments",
        "financial_adjustments",
        "audit_logs",
        "banquet_financial_accounts",
        "banquet_financial_entries",
    }


def _ordinary_state(connection: Connection) -> tuple[str, int]:
    return tuple(
        connection.execute(
            text(
                "SELECT version_num, (SELECT count(*) FROM pg_class "
                "WHERE relnamespace='public'::regnamespace AND relkind='r' "
                "AND relname LIKE 'banquet_%') "
                "FROM public.alembic_version"
            )
        ).one()
    )


@pytest.mark.parametrize(
    "start", [None, V10, ORDINARY], ids=["fresh", "v10-repeat", "current-recovery"]
)
def test_rehearse_online_migration(
    start: str | None, record_property: Callable[[str, object], None]
) -> None:
    assert APP_DATABASE_URL and MIGRATION_DATABASE_URL
    chain = list(ScriptDirectory.from_config(Config("alembic.ini")).walk_revisions())
    assert len(chain) == 14 and chain[0].revision == HEAD
    assert all(current.down_revision == parent.revision for current, parent in pairwise(chain))
    with isolated_postgres(
        APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL, empty=True
    ) as isolated:
        metrics = {}
        with isolated.owner.begin() as connection:
            ordinary = _ordinary_state(connection)
            assert inspect(connection).get_table_names() == []
            if start:
                begin = perf_counter()
                command.upgrade(_config(connection), start)
                metrics["reconstruct_seconds"] = round(perf_counter() - begin, 3)
                _seed_room_history(connection)
                before = _snapshot(connection, LEGACY_TABLES)
                assert connection.scalar(text("SELECT sum(amount) FROM payments")) == Decimal(
                    "100.25"
                )
                assert (
                    connection.scalar(
                        text(
                            "SELECT count(*) FROM stays s JOIN stay_room_assignments a "
                            "ON a.stay_id=s.id "
                            "WHERE s.status='active' AND a.status='active'"
                        )
                    )
                    == 1
                )
        if start == ORDINARY:
            with pytest.raises(DBAPIError) as caught, isolated.owner.begin() as connection:
                reached_last_revision = False

                @event.listens_for(connection, "before_cursor_execute")
                def force_ddl_failure(
                    _connection: Connection,
                    cursor: Cursor[Any],
                    statement: str,
                    _params: object,
                    _context: object,
                    _many: bool,
                ) -> None:
                    nonlocal reached_last_revision
                    if "ADD COLUMN operating_open_minute" in statement:
                        reached_last_revision = True
                        cursor.execute("SELECT 1 / 0")

                command.upgrade(_config(connection), HEAD)
            assert reached_last_revision and isinstance(caught.value.orig, DivisionByZero)
            with isolated.owner.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == start
                assert not any(
                    name.startswith("banquet_") for name in inspect(connection).get_table_names()
                )
                assert not connection.scalar(
                    text("SELECT to_regprocedure('reject_append_only_mutation()')")
                )
                assert _snapshot(connection, LEGACY_TABLES) == before
                assert _ordinary_state(connection) == ordinary
        with isolated.owner.begin() as connection:
            begin = perf_counter()
            command.upgrade(_config(connection), HEAD)
            metrics["upgrade_seconds"] = round(perf_counter() - begin, 3)
            _verify_head(connection)
            if start:
                assert _snapshot(connection, LEGACY_TABLES) == before
            assert _ordinary_state(connection) == ordinary
        if start == V10:
            with isolated.owner.begin() as connection:
                tables = tuple(sorted(Base.metadata.tables))
                before = _snapshot(connection, tables)
                objects_query = text(
                    "SELECT oid, relname, relkind FROM pg_class "
                    "WHERE relnamespace=current_schema()::regnamespace ORDER BY oid"
                )
                objects = connection.execute(objects_query).all()
                begin = perf_counter()
                command.upgrade(_config(connection), HEAD)
                metrics["repeat_seconds"] = round(perf_counter() - begin, 3)
                assert _snapshot(connection, tables) == before
                assert connection.execute(objects_query).all() == objects
                assert connection.scalars(
                    text("SELECT version_num FROM alembic_version")
                ).all() == [HEAD]
        record_property("b08_migration", json.dumps({"start": start, "head": HEAD, **metrics}))
