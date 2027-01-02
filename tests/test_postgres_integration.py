"""Remote PostgreSQL integration tests in run-owned schemas on the configured database."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from threading import Barrier
from time import perf_counter

import pytest
from fastapi.testclient import TestClient
from httpx import Client, Response
from psycopg.errors import UniqueViolation
from sqlalchemy import Engine, event, inspect, select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool
from tests.postgres_schema import (
    APP_DATABASE_URL,
    MIGRATION_DATABASE_URL,
    SchemaConnections,
    isolated_postgres,
)

from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    PaymentMethod,
    PaymentType,
    StaffRole,
)
from stayeasy.core.database import DatabaseManager, unit_of_work
from stayeasy.core.security import hash_password
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.main import create_app
from stayeasy.modules.accounts.bootstrap import bootstrap_initial_admin
from stayeasy.modules.accounts.bootstrap_target import BOOTSTRAP_REVISION
from stayeasy.modules.accounts.models import (
    LoginAttempt,
    Role,
    StaffRoleAssignment,
    StaffSession,
    StaffUser,
)
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.bookings.models import Booking, RoomAllocation, Stay, StayRoomAssignment
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.hotel.models import Floor, Hotel, Room, RoomType
from stayeasy.modules.payments.models import FinancialAdjustment, Payment

DAY = timedelta(days=1)

pytestmark = pytest.mark.postgres


@pytest.fixture
def postgres_schema(request: pytest.FixtureRequest) -> Iterator[SchemaConnections]:
    if APP_DATABASE_URL is None or not APP_DATABASE_URL.strip():
        pytest.skip("STAYEASY_DATABASE_URL is unset in .env.")
    online_migration = request.node.name == "test_postgres_connectivity_version_and_schema"
    with isolated_postgres(
        APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL, online_migration=online_migration
    ) as connections:
        yield connections


@pytest.fixture
def migrated_test_engine(postgres_schema: SchemaConnections) -> Engine:
    return postgres_schema.owner


def test_postgres_connectivity_version_and_schema(migrated_test_engine: Engine) -> None:
    with migrated_test_engine.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar_one()
        assert version
        ext = conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'btree_gist'")
        ).scalar_one_or_none()
        assert ext == "btree_gist"
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == BOOTSTRAP_REVISION
        assert "public" not in conn.scalar(text("SELECT current_schemas(true)"))
        guards = conn.execute(
            text(
                "SELECT r.relname, n.nspname = current_schema() "
                "FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class r ON r.oid = t.tgrelid "
                "JOIN pg_catalog.pg_proc p ON p.oid = t.tgfoid "
                "JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace "
                "WHERE r.relnamespace = current_schema()::regnamespace "
                "AND t.tgname = 'protect_append_only_records' AND t.tgenabled = 'O'"
            )
        ).all()
        assert {tuple(row) for row in guards} == {
            (table, True)
            for table in (
                "payments",
                "financial_adjustments",
                "audit_logs",
                "admin_bootstrap_state",
                "banquet_financial_accounts",
                "banquet_financial_entries",
            )
        }

    tables = set(inspect(migrated_test_engine).get_table_names())
    expected = {
        "staff_users",
        "staff_permission_overrides",
        "staff_sessions",
        "audit_logs",
        "hotels",
        "floors",
        "room_types",
        "rooms",
        "guests",
        "bookings",
        "booking_occupants",
        "room_allocations",
        "stays",
        "payments",
        "idempotency_records",
    }
    assert expected.issubset(tables)
    inspector = inspect(migrated_test_engine)
    assert inspector.get_pk_constraint("bookings")["constrained_columns"] == ["id"]
    assert any(
        fk["referred_table"] == "guests" and fk["constrained_columns"] == ["primary_guest_id"]
        for fk in inspector.get_foreign_keys("bookings")
    )
    assert any(
        constraint["column_names"] == ["scope", "key"]
        for constraint in inspector.get_unique_constraints("idempotency_records")
    )
    assert {
        "uq_stay_room_assignments_active_room",
        "uq_stay_room_assignments_active_stay",
    }.issubset({index["name"] for index in inspector.get_indexes("stay_room_assignments")})


def test_constraints_transactions_timestamps_and_decimal_precision(
    migrated_test_engine: Engine,
) -> None:
    factory = sessionmaker(bind=migrated_test_engine, expire_on_commit=False)
    hotel_id = uuid.uuid4()
    floor_id = uuid.uuid4()
    rt_id = uuid.uuid4()
    room_id = uuid.uuid4()
    guest_id = uuid.uuid4()
    booking_id = uuid.uuid4()
    ts = datetime(2026, 12, 25, 12, 30, 0, tzinfo=UTC)

    with factory() as s, unit_of_work(s):
        s.add(
            Hotel(
                id=hotel_id,
                singleton_key=True,
                name="Test Hotel",
                code="TST",
                timezone="UTC",
                currency_code="INR",
                created_at=ts,
                updated_at=ts,
            )
        )
        s.flush()
        s.add(Floor(id=floor_id, hotel_id=hotel_id, floor_number=1, name="First"))
        s.add(
            RoomType(
                id=rt_id,
                hotel_id=hotel_id,
                code="STD",
                name="Standard",
                max_occupancy=2,
                base_rate=Decimal("1000.10"),
            )
        )
        s.flush()
        s.add(
            Room(
                id=room_id,
                hotel_id=hotel_id,
                room_number="101",
                floor_id=floor_id,
                room_type_id=rt_id,
            )
        )
        s.add(
            Guest(
                id=guest_id,
                hotel_id=hotel_id,
                full_name="Integration Guest",
                normalized_name="integration guest",
            )
        )
        s.flush()
        s.add(
            Booking(
                id=booking_id,
                hotel_id=hotel_id,
                booking_reference="SE-INT-001",
                primary_guest_id=guest_id,
                source=BookingSource.ADVANCE,
                status=BookingStatus.CONFIRMED,
                check_in_date=date(2026, 12, 26),
                check_out_date=date(2026, 12, 28),
                guest_count=1,
                agreed_nightly_rate=Decimal("1000.10"),
                expected_amount=Decimal("2000.20"),
            )
        )
        s.flush()
        s.add(
            RoomAllocation(
                booking_id=booking_id,
                room_id=room_id,
                start_date=date(2026, 12, 26),
                end_date=date(2026, 12, 28),
                agreed_nightly_rate=Decimal("1000.10"),
                status=AllocationStatus.RESERVED,
            )
        )
        s.add(
            Payment(
                receipt_reference="PHASE11-RECEIPT-01",
                hotel_id=hotel_id,
                booking_id=booking_id,
                payment_type=PaymentType.PAYMENT,
                method=PaymentMethod.UPI,
                amount=Decimal("0.10"),
            )
        )
        s.add(
            Payment(
                receipt_reference="PHASE11-RECEIPT-02",
                hotel_id=hotel_id,
                booking_id=booking_id,
                payment_type=PaymentType.PAYMENT,
                method=PaymentMethod.CASH,
                amount=Decimal("0.20"),
            )
        )
        s.add(
            AuditLog(
                actor_id=None,
                action="test.commit",
                target_type="booking",
                target_id=str(booking_id),
                occurred_at=utc_now(),
            )
        )

    # Verify exact NUMERIC(12, 2) sum and UTC timestamp
    with factory() as s:
        loaded_hotel = s.get(Hotel, hotel_id)
        assert loaded_hotel is not None
        assert loaded_hotel.created_at.utcoffset() == UTC.utcoffset(ts)
        total_paid = s.execute(text("SELECT SUM(amount) FROM payments")).scalar_one()
        assert total_paid == Decimal("0.30")

    for statement, state in (
        ("UPDATE bookings SET check_out_date = check_in_date", "23514"),
        ("UPDATE bookings SET primary_guest_id = gen_random_uuid()", "23503"),
        ("UPDATE bookings SET booking_reference = NULL", "23502"),
        ("UPDATE payments SET receipt_reference = 'same'", "42501"),
        (
            "INSERT INTO idempotency_records "
            "(id, scope, key, request_hash, response_status, response_body, created_at) "
            "SELECT gen_random_uuid(), 'phase11', 'duplicate', "
            "repeat('0',64), 200, '{}'::json, now() "
            "FROM generate_series(1,2)",
            "23505",
        ),
    ):
        with factory() as s, pytest.raises((IntegrityError, ProgrammingError)) as error:
            s.execute(text(statement))
        assert getattr(error.value.orig, "sqlstate", None) == state

    # Verify atomic rollback leaves no partial audit or booking row
    rollback_ref = "SE-INT-ROLLBACK"
    with pytest.raises(RuntimeError, match="forced"), factory() as s, unit_of_work(s):
        b = Booking(
            hotel_id=hotel_id,
            booking_reference=rollback_ref,
            primary_guest_id=guest_id,
            source=BookingSource.ADVANCE,
            status=BookingStatus.PENDING,
            check_in_date=date(2026, 12, 29),
            check_out_date=date(2026, 12, 30),
            guest_count=1,
            agreed_nightly_rate=Decimal("1000.00"),
            expected_amount=Decimal("1000.00"),
        )
        s.add(b)
        s.flush()
        s.add(
            AuditLog(
                actor_id=None,
                action="test.rollback",
                target_type="booking",
                target_id=str(b.id),
            )
        )
        raise RuntimeError("forced")

    with factory() as s:
        assert (
            s.execute(
                text("SELECT COUNT(*) FROM bookings WHERE booking_reference = :r"),
                {"r": rollback_ref},
            ).scalar_one()
            == 0
        )
        assert (
            s.execute(
                text("SELECT COUNT(*) FROM audit_logs WHERE action = 'test.rollback'")
            ).scalar_one()
            == 0
        )

    # Concurrent double-booking conflict enforced by PostgreSQL GiST exclusion (23P01)
    gate = Barrier(2, timeout=Settings().db_connect_timeout + 10)

    def _attempt_overlap(_idx: int) -> str:
        with Session(migrated_test_engine) as s:
            try:
                b = Booking(
                    hotel_id=hotel_id,
                    booking_reference=f"SE-RACE-{uuid.uuid4().hex[:8]}",
                    primary_guest_id=guest_id,
                    source=BookingSource.ADVANCE,
                    status=BookingStatus.CONFIRMED,
                    check_in_date=date(2027, 1, 10),
                    check_out_date=date(2027, 1, 12),
                    guest_count=1,
                    agreed_nightly_rate=Decimal("1000.00"),
                    expected_amount=Decimal("2000.00"),
                )
                s.add(b)
                s.flush()
                s.add(
                    RoomAllocation(
                        booking_id=b.id,
                        room_id=room_id,
                        start_date=date(2027, 1, 10),
                        end_date=date(2027, 1, 12),
                        agreed_nightly_rate=Decimal("1000.00"),
                        status=AllocationStatus.RESERVED,
                    )
                )
                gate.wait()
                s.commit()
                return "ok"
            except IntegrityError as exc:
                s.rollback()
                sqlstate = getattr(exc.orig, "sqlstate", None)
                return f"conflict:{sqlstate}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(_attempt_overlap, (1, 2)))
    assert outcomes == ["conflict:23P01", "ok"]
    with factory() as s:
        count = s.scalar(
            text("SELECT count(*) FROM bookings WHERE booking_reference LIKE 'SE-RACE-%'")
        )
        assert count == 1


def test_configured_role_privileges_and_schema_readiness(migrated_test_engine: Engine) -> None:
    with migrated_test_engine.connect() as conn:
        assert conn.scalar(text("SELECT 1")) == 1
        privileges = conn.execute(
            text(
                "SELECT current_database(), current_schema(), current_schemas(false), "
                "has_database_privilege(current_database(), 'CREATE'), "
                "has_schema_privilege(current_schema(), 'CREATE'), "
                "r.rolsuper, r.rolcreatedb, r.rolcreaterole "
                "FROM pg_catalog.pg_roles r WHERE r.rolname = current_user"
            )
        ).one()
        assert privileges[0] == migrated_test_engine.url.database
        assert privileges[2] == [privileges[1]]
        assert privileges[3:5] == (True, True)
        assert conn.scalar(text("SELECT to_regclass('alembic_version') IS NOT NULL")) is True


def test_runtime_cannot_modify_shared_schema_when_separate_role_is_available(
    postgres_schema: SchemaConnections,
) -> None:
    with postgres_schema.runtime.connect() as conn:
        fixture_owner = conn.scalar(
            text(
                "SELECT nspowner = (SELECT oid FROM pg_catalog.pg_roles "
                "WHERE rolname = current_user) "
                "FROM pg_catalog.pg_namespace WHERE nspname = current_schema()"
            )
        )
        if fixture_owner:
            pytest.skip(
                "Separate restricted runtime role cannot be verified with the fixture owner."
            )
        assert conn.scalar(text("SELECT has_schema_privilege(current_schema(), 'CREATE')")) is False
    for statement in (
        "CREATE TABLE privilege_probe (id int)",
        "UPDATE payments SET amount = amount",
        "DELETE FROM audit_logs",
        "DELETE FROM banquet_halls",
        "DELETE FROM banquet_allocations",
        "DELETE FROM banquet_bookings",
    ):
        with postgres_schema.runtime.connect() as conn, pytest.raises(ProgrammingError) as denial:
            conn.execute(text(statement))
        assert getattr(denial.value.orig, "sqlstate", None) == "42501"


def test_pool_exhaustion_is_bounded(migrated_test_engine: Engine) -> None:
    with (
        migrated_test_engine.connect(),
        migrated_test_engine.connect(),
        migrated_test_engine.connect(),
        pytest.raises(SQLAlchemyTimeoutError),
    ):
        migrated_test_engine.connect()


@pytest.fixture
def operational_api(
    postgres_schema: SchemaConnections, request: pytest.FixtureRequest
) -> Iterator[tuple[Client, date, list[str]]]:
    settings = Settings(
        env="test",
        database_url=None,
        hotel_timezone="Asia/Kolkata",
        argon2_memory_cost_kib=8192,
        argon2_time_cost=1,
        argon2_parallelism=1,
    )
    factory = sessionmaker(bind=postgres_schema.runtime, autoflush=False, expire_on_commit=False)

    class ScopedDatabaseManager(DatabaseManager):
        @property
        def is_configured(self) -> bool:
            return True

        def get_engine(self) -> Engine:
            return postgres_schema.runtime

        def get_session_factory(self) -> sessionmaker[Session]:
            return factory

    app = create_app(settings, database_manager=ScopedDatabaseManager(settings))
    email = "phase11-admin@example.invalid"
    password = f"Synthetic!{uuid.uuid4().hex}"
    with factory() as session:
        bootstrap_initial_admin(
            session, email=email, full_name="Synthetic Admin", password=password, settings=settings
        )

    with TestClient(app, base_url="http://testserver/api/v1/") as client:
        assert client.get("health/ready").json()["database"] == "ok"
        login = client.post("auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        use_api_setup = getattr(request, "param", False)
        rooms = _configure_inventory(client) if use_api_setup else _seed_inventory(factory)
        yield client, to_hotel_date(utc_now(), "Asia/Kolkata"), rooms


def _configure_inventory(client: Client) -> list[str]:
    assert (
        client.put(
            "hotel", json={"name": "Phase 11 Hotel", "code": "P11", "timezone": "Asia/Kolkata"}
        ).status_code
        == 200
    )
    floor = client.post("floors", json={"floor_number": 1, "name": "First"})
    assert floor.status_code == 201
    room_type = client.post(
        "room-types",
        json={"code": "STD", "name": "Standard", "max_occupancy": 2, "base_rate": "100.25"},
    )
    assert room_type.status_code == 201
    rooms = []
    for number in ("101", "102", "103"):
        room = client.post(
            "rooms",
            json={
                "room_number": number,
                "floor_id": floor.json()["id"],
                "room_type_id": room_type.json()["id"],
            },
        )
        assert room.status_code == 201
        rooms.append(room.json()["id"])
    return rooms


def _seed_inventory(factory: sessionmaker[Session]) -> list[str]:
    with factory() as session, unit_of_work(session):
        hotel = Hotel(name="Phase 11 Hotel", code="P11", timezone="Asia/Kolkata")
        session.add(hotel)
        session.flush()
        floor = Floor(hotel_id=hotel.id, floor_number=1, name="First")
        room_type = RoomType(
            hotel_id=hotel.id,
            code="STD",
            name="Standard",
            base_rate=Decimal("100.25"),
            max_occupancy=2,
        )
        rooms = [
            Room(
                hotel_id=hotel.id,
                room_number=number,
                floor=floor,
                room_type=room_type,
            )
            for number in ("101", "102", "103")
        ]
        session.add_all(rooms)
        session.flush()
        return [str(room.id) for room in rooms]


def _create_guest(client: Client) -> str:
    response = client.post("guests", json={"full_name": "Synthetic Audit Guest"})
    assert response.status_code == 201
    guest_id: str = response.json()["guest"]["id"]
    return guest_id


def _reservation(client: Client, *, guest: str, room: str, arrival: date, departure: date) -> str:
    response = client.post(
        "reservations",
        json={
            "primary_guest_id": guest,
            "room_id": room,
            "check_in_date": arrival.isoformat(),
            "check_out_date": departure.isoformat(),
            "source": "advance",
        },
    )
    assert response.status_code == 201
    booking_id: str = response.json()["id"]
    return booking_id


def _race(*operations: Callable[[], Response]) -> list[Response]:
    gate = Barrier(len(operations), timeout=8)

    def run(operation: Callable[[], Response]) -> Response:
        gate.wait()
        return operation()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        futures = [pool.submit(run, operation) for operation in operations]
        return [future.result(timeout=Settings().db_connect_timeout + 30) for future in futures]


def test_inventory_parent_deactivation_and_room_activation_cannot_both_commit(
    operational_api: tuple[Client, date, list[str]],
) -> None:
    client, _, rooms = operational_api
    room = client.get(f"rooms/{rooms[0]}").json()
    for room_id in rooms:
        response = client.post(
            f"rooms/{room_id}/deactivate", json={"reason": "Test inactive inventory"}
        )
        assert response.status_code == 200
    for parent, field, inactive_code, used_code in (
        ("floors", "floor_id", "floor_inactive", "floor_has_active_rooms"),
        ("room-types", "room_type_id", "room_type_inactive", "room_type_has_active_rooms"),
    ):
        parent_path = f"{parent}/{room[field]}"
        activate_path = f"rooms/{room['id']}/activate"
        activation, deactivation = _race(
            partial(client.post, activate_path, json={"reason": "Test activation"}),
            partial(client.patch, parent_path, json={"is_active": False}),
        )
        assert sorted([activation.status_code, deactivation.status_code]) == [200, 409]
        if deactivation.status_code == 200:
            assert activation.json()["error"]["code"] == inactive_code
            assert client.get(f"rooms/{room['id']}").json()["is_active"] is False
            assert client.patch(parent_path, json={"is_active": True}).status_code == 200
        else:
            assert deactivation.json()["error"]["code"] == used_code
            assert client.get(parent_path).json()["is_active"] is True
            assert (
                client.post(
                    f"rooms/{room['id']}/deactivate", json={"reason": "Reset test room"}
                ).status_code
                == 200
            )


@pytest.mark.parametrize("operational_api", [True], indirect=True, ids=["api-inventory"])
def test_advance_booking_settlement_checkout_and_reports(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    balance_url = f"reservations/{booking}/balance"
    pay_url = f"reservations/{booking}/payments"
    overview = client.get("dashboard/overview")
    assert overview.status_code == 200
    assert overview.json()["occupied_rooms"] == 0
    assert overview.json()["reserved_not_occupied_rooms"] == 1

    receipt = client.post(pay_url, json={"method": "upi", "amount": "25.10"})
    assert receipt.status_code == 201
    receipt_id = uuid.UUID(receipt.json()["id"])
    assert Decimal(client.get(balance_url).json()["outstanding_balance"]) == Decimal("75.15")
    checkin = client.post(f"reservations/{booking}/check-in", json={})
    assert checkin.status_code == 201
    stay = checkin.json()["id"]
    checkout_url = f"stays/{stay}/check-out"
    blocked = client.post(checkout_url, json={})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "outstanding_balance"

    def record_final_receipt() -> Response:
        return client.post(
            pay_url,
            json={"method": "cash", "amount": "75.15"},
            headers={"Idempotency-Key": "phase11-final-receipt"},
        )

    payments = _race(record_final_receipt, record_final_receipt)
    assert sorted(r.status_code for r in payments) == [200, 201]
    assert len({r.json()["id"] for r in payments}) == 1
    assert client.post(checkout_url, json={}).status_code == 200
    assert client.get(f"rooms/{rooms[0]}").json()["operational_state"] == "cleaning"
    checkins = client.get("reports/check-ins", params={"from_date": day.isoformat()})
    checkouts = client.get("reports/check-outs", params={"from_date": day.isoformat()})
    assert checkins.json()["total"] == checkouts.json()["total"] == 1
    assert checkouts.json()["balance_basis"] == "current_live_balance"
    history = client.get(f"guests/{guest}/bookings")
    assert history.status_code == 200
    assert [(item["id"], item["stay"]["id"]) for item in history.json()["items"]] == [
        (booking, stay)
    ]
    with Session(migrated_test_engine) as session:
        persisted = session.get(Stay, uuid.UUID(stay))
        assert persisted is not None and persisted.actual_check_out_at is not None
        assert persisted.checked_in_by_id == persisted.checked_out_by_id
        assert [a.status.value for a in persisted.room_assignments] == ["ended"]
        receipts = session.scalars(
            select(Payment).where(Payment.booking_id == uuid.UUID(booking))
        ).all()
        assert len(receipts) == 2
        assert sum((p.amount for p in receipts), Decimal(0)) == Decimal("100.25")
        allocation = session.scalar(
            select(RoomAllocation).where(RoomAllocation.booking_id == uuid.UUID(booking))
        )
        assert allocation is not None and allocation.status == AllocationStatus.RELEASED
    with migrated_test_engine.connect() as connection, pytest.raises(ProgrammingError) as error:
        connection.execute(
            text("UPDATE payments SET amount = 1.00 WHERE id = :id"), {"id": receipt_id}
        )
    assert getattr(error.value.orig, "sqlstate", None) == "42501"
    with Session(migrated_test_engine) as session:
        original = session.get(Payment, receipt_id)
        assert original is not None and original.amount == Decimal("25.10")


def test_walk_in_extension_transfer_and_conflict_rollback(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    walk_in = client.post(
        "stays/walk-in",
        json={
            "new_guest": {"full_name": "Synthetic Walk-in Guest"},
            "room_id": rooms[0],
            "check_in_date": day.isoformat(),
            "check_out_date": (day + DAY).isoformat(),
        },
    )
    assert walk_in.status_code == 201
    stay = walk_in.json()["id"]
    booking = walk_in.json()["booking_id"]
    guest = walk_in.json()["primary_guest"]["id"]
    _reservation(client, guest=guest, room=rooms[0], arrival=day + 2 * DAY, departure=day + 3 * DAY)
    extension = f"stays/{stay}/extend"
    assert (
        client.post(extension, json={"new_check_out_date": (day + 3 * DAY).isoformat()}).status_code
        == 409
    )
    accepted = client.post(extension, json={"new_check_out_date": (day + 2 * DAY).isoformat()})
    assert accepted.status_code == 200
    assert Decimal(accepted.json()["expected_amount"]) == Decimal("200.50")
    transfer = f"stays/{stay}/transfer-room"
    override = client.post(
        transfer,
        json={
            "new_room_id": rooms[1],
            "reason": "Attempted repricing",
            "nightly_rate_override": "999.00",
        },
    )
    assert override.status_code == 400
    assert override.json()["error"]["code"] == "transfer_rate_override_not_allowed"
    assert (
        client.post(
            transfer, json={"new_room_id": rooms[0], "reason": "Invalid same room"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            transfer, json={"new_room_id": rooms[1], "reason": "Synthetic room change"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"reservations/{booking}/discounts",
            json={"amount": "10.00", "reason": "Approved adjustment after transfer"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"reservations/{booking}/payments", json={"method": "card", "amount": "190.50"}
        ).status_code
        == 201
    )
    assert client.post(f"stays/{stay}/check-out", json={}).status_code == 200
    with Session(migrated_test_engine) as session:
        stay_row = session.get(Stay, uuid.UUID(stay))
        assert stay_row is not None
        assignments = sorted(stay_row.room_assignments, key=lambda row: row.assigned_at)
        assert [(str(a.room_id), a.status.value) for a in assignments] == [
            (rooms[0], "transferred"),
            (rooms[1], "ended"),
        ]
        assert assignments[0].ended_at == assignments[1].assigned_at
        assert stay_row.booking.check_out_date == day + 2 * DAY
        assert stay_row.booking.expected_amount == Decimal("200.50")
        assert all(a.agreed_nightly_rate == Decimal("100.25") for a in stay_row.booking.allocations)


def test_unsettled_checkout_records_manager_approval(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest_id = _create_guest(client)
    booking = _reservation(client, guest=guest_id, room=rooms[0], arrival=day, departure=day + DAY)
    check_in = client.post(f"reservations/{booking}/check-in", json={})
    assert check_in.status_code == 201
    checkout_url = f"stays/{check_in.json()['id']}/check-out"
    missing_reason = client.post(checkout_url, json={"override_balance_check": True})
    assert missing_reason.status_code == 400
    approved = client.post(
        checkout_url,
        json={"override_balance_check": True, "override_reason": "Approved receivable"},
    )
    assert approved.status_code == 200
    assert Decimal(approved.json()["outstanding_balance"]) == Decimal("100.25")
    with Session(migrated_test_engine) as session:
        entry = session.scalars(
            select(AuditLog).where(
                AuditLog.action == "stay.checked_out", AuditLog.target_type == "booking"
            )
        ).one()
        assert entry.new_values is not None
        approval = entry.new_values["settlement_exception"]
        assert approval["responsible_staff_id"] == approval["approving_manager_id"]
        assert approval["approving_manager_id"] == str(entry.actor_id)
        assert approval["reason"] == "Approved receivable"
        assert approval["outstanding_amount"] == "100.25"
        assert datetime.fromisoformat(approval["approved_at"]).tzinfo is not None
        assert session.scalars(select(Payment)).all() == []


def test_cancellation_release_refund_and_reversal_history(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(
        client, guest=guest, room=rooms[0], arrival=day + DAY, departure=day + 2 * DAY
    )
    pay_url = f"reservations/{booking}/payments"
    receipts = [
        client.post(pay_url, json={"method": "cash", "amount": amount})
        for amount in ("25.00", "15.00")
    ]
    assert [r.status_code for r in receipts] == [201, 201]
    assert (
        client.post(
            f"reservations/{booking}/cancel", json={"reason": "Synthetic cancellation"}
        ).status_code
        == 200
    )
    refund = f"payments/{receipts[0].json()['id']}/refund"

    def refund_request() -> Response:
        return client.post(refund, json={"amount": "20.00", "reason": "Synthetic refund"})

    assert sorted(r.status_code for r in _race(refund_request, refund_request)) == [201, 409]
    reverse = f"payments/{receipts[1].json()['id']}/reverse"

    def reverse_request() -> Response:
        return client.post(reverse, json={"reason": "Synthetic reversal"})

    assert sorted(r.status_code for r in _race(reverse_request, reverse_request)) == [201, 409]
    _reservation(client, guest=guest, room=rooms[0], arrival=day + DAY, departure=day + 2 * DAY)
    history = client.get(f"reservations/{booking}/financial-history")
    assert history.status_code == 200
    collections = client.get("reports/collections", params={"from_date": day.isoformat()})
    assert collections.status_code == 200
    totals = collections.json()
    assert Decimal(totals["gross_receipts"]) == Decimal("40.00")
    assert Decimal(totals["completed_refunds"]) == Decimal("20.00")
    assert Decimal(totals["payment_reversals"]) == Decimal("15.00")
    assert Decimal(totals["net_recorded_collections"]) == Decimal("5.00")
    reconciliation = client.get(f"reservations/{booking}/reconcile")
    assert reconciliation.status_code == 200
    record = reconciliation.json()
    assert record["is_consistent"] and record["anomalies"] == []
    assert Decimal(record["net_received"]) == Decimal("5.00")
    assert record["payments_count"] == 4
    with Session(migrated_test_engine) as session:
        rows = session.scalars(
            select(Payment).where(Payment.booking_id == uuid.UUID(booking))
        ).all()
        assert sorted((r.payment_type.value, r.amount) for r in rows) == [
            ("payment", Decimal("15.00")),
            ("payment", Decimal("25.00")),
            ("refund", Decimal("20.00")),
            ("reversal", Decimal("15.00")),
        ]
        actual = session.get(Booking, uuid.UUID(booking))
        assert actual is not None and actual.status == BookingStatus.CANCELLED
        assert [a.status for a in actual.allocations] == [AllocationStatus.CANCELLED]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE payments SET amount = amount",
        "DELETE FROM financial_adjustments",
        "UPDATE audit_logs SET action = action",
    ],
)
def test_database_refuses_changes_to_append_only_history(
    statement: str, migrated_test_engine: Engine
) -> None:
    with migrated_test_engine.connect() as connection, pytest.raises(ProgrammingError) as exc:
        connection.execute(text(statement))
    assert getattr(exc.value.orig, "sqlstate", None) == "42501"
    assert "append-only" in str(exc.value.orig)


@pytest.mark.parametrize(
    ("room_index", "offset_days", "expected"),
    [(0, 0, [201, 409]), (1, 0, [201, 201]), (0, 1, [201, 201])],
    ids=["overlap", "different-rooms", "adjacent"],
)
def test_concurrent_reservation_windows(
    operational_api: tuple[Client, date, list[str]],
    migrated_test_engine: Engine,
    room_index: int,
    offset_days: int,
    expected: list[int],
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)

    def book(index: int, arrival: date) -> Response:
        return client.post(
            "reservations",
            json={
                "primary_guest_id": guest,
                "room_id": rooms[index],
                "check_in_date": arrival.isoformat(),
                "check_out_date": (arrival + DAY).isoformat(),
            },
        )

    results = _race(lambda: book(0, day), lambda: book(room_index, day + offset_days * DAY))
    assert sorted(r.status_code for r in results) == expected
    with Session(migrated_test_engine) as session:
        rows = session.scalars(select(RoomAllocation)).all()
        assert len(rows) == expected.count(201)
        assert all(a.status == AllocationStatus.RESERVED for a in rows)


def test_cancel_competing_with_amendment_releases_allocation(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    path = f"reservations/{booking}"
    cancelled, amended = _race(
        lambda: client.post(f"{path}/cancel", json={"reason": "Synthetic cancellation"}),
        lambda: client.patch(path, json={"room_id": rooms[1], "reason": "Synthetic amendment"}),
    )
    assert cancelled.status_code == 200
    assert amended.status_code in (200, 409)
    with Session(migrated_test_engine) as session:
        row = session.get(Booking, uuid.UUID(booking))
        assert row is not None and row.status == BookingStatus.CANCELLED
        assert {a.status for a in row.allocations} <= {
            AllocationStatus.CANCELLED,
            AllocationStatus.RELEASED,
        }


@pytest.mark.parametrize("same_reservation", [True, False], ids=["same-booking", "same-room"])
def test_concurrent_checkins_leave_one_physical_assignment(
    operational_api: tuple[Client, date, list[str]],
    migrated_test_engine: Engine,
    same_reservation: bool,
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    first = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    second = first
    if not same_reservation:
        second = _reservation(
            client, guest=guest, room=rooms[0], arrival=day + DAY, departure=day + 2 * DAY
        )
    results = _race(
        lambda: client.post(f"reservations/{first}/check-in", json={}),
        lambda: client.post(f"reservations/{second}/check-in", json={}),
    )
    assert sorted(r.status_code for r in results) == [201, 409]
    with Session(migrated_test_engine) as session:
        assignments = session.scalars(select(StayRoomAssignment)).all()
        assert len(assignments) == 1
        assert assignments[0].status.value == "active"
        assert str(assignments[0].room_id) == rooms[0]
        assignment = assignments[0]
        with pytest.raises(IntegrityError) as duplicate_stay, session.begin_nested():
            session.add(
                StayRoomAssignment(
                    hotel_id=assignment.hotel_id,
                    stay_id=assignment.stay_id,
                    room_id=uuid.UUID(rooms[1]),
                    allocation_id=assignment.allocation_id,
                    assigned_at=utc_now(),
                )
            )
            session.flush()
        assert isinstance(duplicate_stay.value.orig, UniqueViolation)
        assert duplicate_stay.value.orig.diag.constraint_name == (
            "uq_stay_room_assignments_active_stay"
        )
        if not same_reservation:
            winner = str(assignment.stay.booking_id)
            other_booking = second if winner == first else first
            with pytest.raises(IntegrityError) as duplicate_room, session.begin_nested():
                other_stay = Stay(
                    hotel_id=assignment.hotel_id,
                    booking_id=uuid.UUID(other_booking),
                    actual_check_in_at=utc_now(),
                )
                session.add(other_stay)
                session.flush()
                session.add(
                    StayRoomAssignment(
                        hotel_id=assignment.hotel_id,
                        stay_id=other_stay.id,
                        room_id=assignment.room_id,
                        allocation_id=assignment.allocation_id,
                        assigned_at=utc_now(),
                    )
                )
                session.flush()
            assert isinstance(duplicate_room.value.orig, UniqueViolation)
            assert duplicate_room.value.orig.diag.constraint_name == (
                "uq_stay_room_assignments_active_room"
            )
            assert len(session.scalars(select(Stay)).all()) == 1


def test_two_transfers_competing_for_same_destination(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    stays = []
    for room in rooms[:2]:
        booking = _reservation(client, guest=guest, room=room, arrival=day, departure=day + DAY)
        checked_in = client.post(f"reservations/{booking}/check-in", json={})
        assert checked_in.status_code == 201
        stays.append(checked_in.json()["id"])

    def transfer(stay_id: str) -> Response:
        return client.post(
            f"stays/{stay_id}/transfer-room",
            json={"new_room_id": rooms[2], "reason": "Synthetic competing transfer"},
        )

    assert sorted(
        r.status_code
        for r in _race(
            lambda: transfer(stays[0]),
            lambda: transfer(stays[1]),
        )
    ) == [200, 409]
    with Session(migrated_test_engine) as session:
        assignments = session.scalars(select(StayRoomAssignment)).all()
        assert sum(a.status.value == "active" for a in assignments) == 2
        assert sum(a.status.value == "transferred" for a in assignments) == 1
        destination = [a for a in assignments if str(a.room_id) == rooms[2]]
        assert len(destination) == 1 and destination[0].status.value == "active"


def test_staff_granular_permissions_and_session_revocation(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, _ = operational_api
    email = "phase11-reception@example.invalid"
    password = f"Synthetic!{uuid.uuid4().hex}"
    created = client.post(
        "staff",
        json={
            "email": email,
            "password": password,
            "full_name": "Synthetic Reception",
            "role": "receptionist",
        },
    )
    assert created.status_code == 201
    staff = created.json()["id"]
    login = client.post("auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    reception = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("dashboard/overview", headers=reception).status_code == 200
    assert (
        client.get(
            "reports/collections", headers=reception, params={"from_date": day.isoformat()}
        ).status_code
        == 403
    )
    assert client.get("staff", headers=reception).status_code == 403
    assert client.get("auth/me", headers={"Authorization": ""}).status_code == 401
    assert client.post("auth/logout", headers=reception).status_code == 204
    assert client.get("auth/me", headers=reception).status_code == 401
    login = client.post("auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    active_reception = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.post(f"staff/{staff}/deactivate").status_code == 200
    assert client.get("auth/me", headers=active_reception).status_code == 401
    assert client.post("auth/login", json={"email": email, "password": password}).status_code == 401
    with Session(migrated_test_engine) as session:
        sessions = session.scalars(
            select(StaffSession).where(StaffSession.staff_user_id == uuid.UUID(staff))
        ).all()
        assert len(sessions) == 2
        assert all(item.revoked_at is not None for item in sessions)
        assert all(item.token_hash != login.json()["access_token"] for item in sessions)


def test_concurrent_amendments_leave_only_one_active_allocation(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)

    def amend(room: str) -> Response:
        return client.patch(
            f"reservations/{booking}", json={"room_id": room, "reason": "Synthetic amendment"}
        )

    assert [r.status_code for r in _race(lambda: amend(rooms[1]), lambda: amend(rooms[2]))] == [
        200,
        200,
    ]
    with Session(migrated_test_engine) as session:
        row = session.get(Booking, uuid.UUID(booking))
        assert row is not None and len(row.allocations) == 3
        reserved = [a for a in row.allocations if a.status == AllocationStatus.RESERVED]
        assert len(reserved) == 1 and str(reserved[0].room_id) in rooms[1:]


def test_extension_competes_with_future_reservation(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    checked_in = client.post(f"reservations/{booking}/check-in", json={})
    assert checked_in.status_code == 201
    stay = checked_in.json()["id"]
    extended, booked = _race(
        lambda: client.post(
            f"stays/{stay}/extend", json={"new_check_out_date": (day + 2 * DAY).isoformat()}
        ),
        lambda: client.post(
            "reservations",
            json={
                "primary_guest_id": guest,
                "room_id": rooms[0],
                "check_in_date": (day + DAY).isoformat(),
                "check_out_date": (day + 2 * DAY).isoformat(),
            },
        ),
    )
    assert (extended.status_code, booked.status_code) in [(200, 409), (409, 201)]
    with Session(migrated_test_engine) as session:
        rows = session.scalars(select(RoomAllocation).order_by(RoomAllocation.start_date)).all()
        if extended.status_code == 200:
            assert len(rows) == 1 and rows[0].end_date == day + 2 * DAY
        else:
            assert len(rows) == 2 and rows[0].end_date == rows[1].start_date == day + DAY


def test_checkout_competes_with_transfer(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    checked_in = client.post(f"reservations/{booking}/check-in", json={})
    assert checked_in.status_code == 201
    stay = checked_in.json()["id"]
    payment = client.post(
        f"reservations/{booking}/payments", json={"method": "cash", "amount": "100.25"}
    )
    assert payment.status_code == 201
    checkout, transfer = _race(
        lambda: client.post(f"stays/{stay}/check-out", json={}),
        lambda: client.post(
            f"stays/{stay}/transfer-room",
            json={"new_room_id": rooms[1], "reason": "Synthetic checkout race"},
        ),
    )
    assert checkout.status_code == 200 and transfer.status_code in (200, 409)
    with Session(migrated_test_engine) as session:
        row = session.get(Stay, uuid.UUID(stay))
        assert row is not None and row.actual_check_out_at is not None
        assert not any(a.status.value == "active" for a in row.room_assignments)
        assert len(row.room_assignments) == (2 if transfer.status_code == 200 else 1)


def test_reserved_room_cannot_be_deactivated_during_checkin(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    checkin, deactivate = _race(
        lambda: client.post(f"reservations/{booking}/check-in", json={}),
        lambda: client.post(f"rooms/{rooms[0]}/deactivate", json={"reason": "Synthetic race"}),
    )
    assert checkin.status_code == 201 and deactivate.status_code == 409
    with Session(migrated_test_engine) as session:
        room = session.get(Room, uuid.UUID(rooms[0]))
        assert room is not None and room.is_active
        assignment = session.scalar(
            select(StayRoomAssignment).where(StayRoomAssignment.room_id == room.id)
        )
        assert assignment is not None and assignment.status.value == "active"


def test_concurrent_discounts_and_payment_competing_with_checkout(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, day, rooms = operational_api
    guest = _create_guest(client)
    booking = _reservation(client, guest=guest, room=rooms[0], arrival=day, departure=day + DAY)
    checked_in = client.post(f"reservations/{booking}/check-in", json={})
    assert checked_in.status_code == 201
    stay = checked_in.json()["id"]

    def discount() -> Response:
        return client.post(
            f"reservations/{booking}/discounts",
            json={"amount": "70.00", "reason": "Synthetic discount"},
        )

    assert sorted(r.status_code for r in _race(discount, discount)) == [201, 409]
    payment, checkout = _race(
        lambda: client.post(
            f"reservations/{booking}/payments", json={"method": "cash", "amount": "30.25"}
        ),
        lambda: client.post(f"stays/{stay}/check-out", json={}),
    )
    assert payment.status_code == 201 and checkout.status_code in (200, 409)
    if checkout.status_code == 409:
        assert checkout.json()["error"]["code"] == "outstanding_balance"
        assert client.post(f"stays/{stay}/check-out", json={}).status_code == 200
    with Session(migrated_test_engine) as session:
        row = session.get(Stay, uuid.UUID(stay))
        assert row is not None and row.actual_check_out_at is not None
        amounts = session.scalars(select(FinancialAdjustment.amount)).all()
        assert amounts == [Decimal("70.00")]
        assert session.scalars(select(Payment.amount)).all() == [Decimal("30.25")]


def test_concurrent_demote_and_deactivate_protect_both_administrators(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, _, _ = operational_api
    first = client.get("auth/me").json()["id"]
    email = "phase11-second-admin@example.invalid"
    password = f"Synthetic!{uuid.uuid4().hex}"
    # A historically provisioned second administrator is protected as well.
    with Session(migrated_test_engine) as db, unit_of_work(db):
        role = db.scalars(select(Role).where(Role.code == StaffRole.ADMIN)).one()
        second = str(uuid.uuid4())
        db.add(
            StaffUser(
                id=uuid.UUID(second),
                email=email,
                full_name="Second Admin",
                role=StaffRole.ADMIN,
                password_hash=hash_password(
                    password, memory_cost_kib=8192, time_cost=1, parallelism=1
                ),
            )
        )
        db.flush()
        db.add(
            StaffRoleAssignment(
                staff_user_id=uuid.UUID(second), role_id=role.id, assigned_at=utc_now()
            )
        )
    login = client.post("auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    second_auth = {"Authorization": f"Bearer {login.json()['access_token']}"}
    results = _race(
        lambda: client.put(f"staff/{second}/roles", json={"roles": ["manager"]}),
        lambda: client.post(f"staff/{first}/deactivate", headers=second_auth),
    )
    assert [response.status_code for response in results] == [403, 403]
    with Session(migrated_test_engine) as session:
        surviving = session.scalars(
            select(StaffUser.id).where(StaffUser.is_active, StaffUser.role == StaffRole.ADMIN)
        ).all()
        assert set(surviving) == {uuid.UUID(first), uuid.UUID(second)}


def test_concurrent_first_login_failures_count_both_attempts(
    operational_api: tuple[Client, date, list[str]], migrated_test_engine: Engine
) -> None:
    client, _, _ = operational_api
    email = "phase11-unknown@example.invalid"

    def invalid_login() -> Response:
        return client.post("auth/login", json={"email": email, "password": "synthetic-invalid"})

    assert [r.status_code for r in _race(invalid_login, invalid_login)] == [401, 401]
    with Session(migrated_test_engine) as session:
        counters = session.scalars(select(LoginAttempt.failed_count)).all()
        assert counters == [2]
    assert [invalid_login().status_code for _ in range(3)] == [401, 401, 401]
    assert invalid_login().status_code == 429


def test_bounded_operational_performance(
    operational_api: tuple[Client, date, list[str]],
    migrated_test_engine: Engine,
    postgres_schema: SchemaConnections,
    record_property: Callable[[str, object], None],
) -> None:
    client, day, rooms = operational_api
    guest_id = _create_guest(client)
    with Session(migrated_test_engine) as session, unit_of_work(session):
        hotel_id = session.scalars(select(Hotel.id)).one()
        for i in range(24):
            start = day - (i + 1) * DAY
            booking_id = uuid.uuid4()
            session.add(
                Booking(
                    id=booking_id,
                    hotel_id=hotel_id,
                    primary_guest_id=uuid.UUID(guest_id),
                    booking_reference=f"BENCH-{i:03d}",
                    source=BookingSource.ADVANCE,
                    status=BookingStatus.CHECKED_OUT,
                    check_in_date=start,
                    check_out_date=start + DAY,
                    guest_count=1,
                    agreed_nightly_rate=Decimal("100.25"),
                    expected_amount=Decimal("100.25"),
                )
            )
        session.flush()
        for i, booking in enumerate(session.scalars(select(Booking)).all()):
            session.add(
                Payment(
                    receipt_reference=f"BENCH-PAY-{i:03d}",
                    hotel_id=hotel_id,
                    booking_id=booking.id,
                    method=PaymentMethod.UPI,
                    amount=Decimal("25.00"),
                )
            )

    connection_samples: dict[str, list[float]] = {
        "first_guarded_checkout": [],
        "warm_guarded_checkout": [],
        "warm_select_one": [],
    }
    engine = postgres_schema.runtime
    for _ in range(3):
        engine.dispose()
        probe_started = perf_counter()
        with engine.connect():
            connection_samples["first_guarded_checkout"].append(
                round((perf_counter() - probe_started) * 1000, 2)
            )
        probe_started = perf_counter()
        with engine.connect() as connection:
            connection_samples["warm_guarded_checkout"].append(
                round((perf_counter() - probe_started) * 1000, 2)
            )
            probe_started = perf_counter()
            assert connection.scalar(text("SELECT 1")) == 1
            connection_samples["warm_select_one"].append(
                round((perf_counter() - probe_started) * 1000, 2)
            )
    assert isinstance(engine.pool, QueuePool) and engine.pool.checkedout() == 0

    measurements: dict[str, list[list[float]]] = {}
    statements: list[float] = []
    starts: list[float] = []

    def before(*_args: object) -> None:
        starts.append(perf_counter())

    def after(*_args: object) -> None:
        statements.append((perf_counter() - starts.pop()) * 1000)

    def sample(name: str, call: Callable[[], Response], status: int = 200) -> Response:
        statements.clear()
        start = perf_counter()
        response = call()
        elapsed = (perf_counter() - start) * 1000
        assert response.status_code == status
        measurements.setdefault(name, []).append(
            [round(elapsed, 2), len(statements), round(sum(statements), 2)]
        )
        return response

    event.listen(postgres_schema.runtime, "before_cursor_execute", before)
    event.listen(postgres_schema.runtime, "after_cursor_execute", after)
    try:
        for i in range(3):
            arrival, departure = (day + i * DAY).isoformat(), (day + (i + 1) * DAY).isoformat()
            sample("auth_session_me", lambda: client.get("auth/me"))
            sample(
                "availability",
                partial(
                    client.get,
                    "availability/rooms",
                    params={"check_in_date": arrival, "check_out_date": departure},
                ),
            )
            reservation = sample(
                "reservation_creation",
                partial(
                    client.post,
                    "reservations",
                    json={
                        "primary_guest_id": guest_id,
                        "room_id": rooms[0],
                        "check_in_date": arrival,
                        "check_out_date": departure,
                    },
                ),
                201,
            ).json()
            sample(
                "guest_search", lambda: client.post("guests/search", json={"query": "synthetic"})
            )
            sample("dashboard_overview", lambda: client.get("dashboard/overview"))
            sample(
                "payment_recording",
                partial(
                    client.post,
                    f"reservations/{reservation['id']}/payments",
                    json={"method": "cash", "amount": "20.00"},
                ),
                201,
            )
            sample("collection_reporting", lambda: client.get("reports/collections"))
            sample(
                "outstanding_balance_reporting", lambda: client.get("reports/outstanding-balances")
            )
    finally:
        event.remove(postgres_schema.runtime, "before_cursor_execute", before)
        event.remove(postgres_schema.runtime, "after_cursor_execute", after)

    plans = {
        "allocation_window": (
            "SELECT room_id FROM room_allocations WHERE status IN ('reserved', 'occupied') "
            "AND start_date < :departure AND end_date > :arrival"
        ),
        "guest_search": "SELECT id FROM guests WHERE normalized_name ILIKE '%synthetic%' LIMIT 25",
        "payment_time_window": (
            "SELECT payment_type, sum(amount) FROM payments WHERE occurred_at >= :midnight "
            "GROUP BY payment_type"
        ),
    }
    with migrated_test_engine.connect() as connection:
        summary = {}
        for name, query in plans.items():
            plan = connection.execute(
                text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {query}"),
                {
                    "arrival": day,
                    "departure": day + DAY,
                    "midnight": datetime.combine(day, datetime.min.time(), tzinfo=UTC),
                },
            ).scalar_one()[0]
            summary[name] = {
                "nodes": [
                    plan["Plan"]["Node Type"],
                    *[item["Node Type"] for item in plan["Plan"].get("Plans", [])],
                ],
                "execution_ms": plan["Execution Time"],
            }
    assert engine.pool.checkedout() == 0
    result = json.dumps(
        {
            "measurements_ms_count_dbapi_ms": measurements,
            "connection_samples_ms": connection_samples,
            "plans": summary,
        }
    )
    record_property("phase11_performance", result)
    print(result)  # noqa: T201
