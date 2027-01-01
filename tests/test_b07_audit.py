"""Independent defensive checks spanning reporting, sessions and transaction rollback."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select
from tests.conftest import make_actor, override_db_dependency
from tests.test_postgres_banquet import BanquetFixture
from tests.test_postgres_banquet import banquet_fixture as banquet_fixture
from tests.test_postgres_banquet_booking import _at, _clock, _create, _inventory, _request
from tests.test_postgres_banquet_financials import _booking_path, _send

from stayeasy.api.deps import get_current_actor
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import BookingSource, BookingStatus, StaffRole
from stayeasy.core.database import get_db, unit_of_work
from stayeasy.core.security import generate_opaque_token, hash_opaque_token
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import StaffSession
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.banquet import bookings
from stayeasy.modules.banquet.allocation_models import BanquetAllocation
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState
from stayeasy.modules.bookings.models import Booking
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.hotel.models import Room, RoomType
from stayeasy.modules.payments.models import IdempotencyRecord, Payment
from stayeasy.modules.reports import service as room_reports


@pytest.mark.parametrize(
    ("route", "removed"),
    [
        ("daily", Permission.REPORTS_COLLECTIONS_READ),
        ("pending-balances", Permission.REPORTS_OUTSTANDING_READ),
    ],
)
def test_legacy_room_reports_require_their_financial_grant(
    client: TestClient,
    route: str,
    removed: Permission,
) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    actor = make_actor(StaffRole.MANAGER, denied_permissions={removed})
    assert actor.has_permission(Permission.REPORTS_READ)
    app.dependency_overrides[get_current_actor] = lambda: actor
    app.dependency_overrides[get_db] = override_db_dependency
    response = client.get(f"/api/v1/reports/{route}")
    assert response.status_code == 403
    assert removed in response.json()["error"]["details"]["missing_permissions"]


@pytest.mark.postgres
def test_expired_and_revoked_sessions_cannot_read_combined_or_banquet_data(
    banquet: BanquetFixture,
) -> None:
    now = utc_now()
    expired, revoked = generate_opaque_token(), generate_opaque_token()
    owner = banquet.actors[StaffRole.ADMIN]
    with banquet.factory() as db, unit_of_work(db):
        db.add_all(
            [
                StaffSession(
                    staff_user_id=owner,
                    token_hash=hash_opaque_token(expired),
                    created_at=now - timedelta(hours=3),
                    expires_at=now - timedelta(hours=1),
                ),
                StaffSession(
                    staff_user_id=owner,
                    token_hash=hash_opaque_token(revoked),
                    created_at=now - timedelta(hours=1),
                    expires_at=now + timedelta(hours=1),
                    revoked_at=now,
                ),
            ]
        )
    for token in (expired, revoked):
        headers = {"Authorization": f"Bearer {token}"}
        assert banquet.client.get("dashboard/combined", headers=headers).status_code == 401
        assert banquet.client.get("banquet/calendar", headers=headers).status_code == 401


@pytest.mark.postgres
@pytest.mark.parametrize("operation", ["reschedule", "change-hall", "start", "complete"])
def test_booked_allocation_and_audit_rollback_when_lifecycle_write_fails(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    inv = _inventory(banquet)
    booking_id = _create(banquet, _request(inv, 60, 120))
    path = _booking_path(booking_id)
    payload: dict[str, object] = {"reason": "Synthetic lifecycle change"}
    if operation == "reschedule":
        payload.update(start_at=_at(70).isoformat(), end_at=_at(130).isoformat())
    if operation == "change-hall":
        payload.update(hall_id=str(inv.halls[1]), layout_id=None, retain_agreed_rate=True)
    if operation in ("start", "complete"):
        _clock(monkeypatch, 80)
    if operation == "complete":
        assert _send(banquet, f"{path}/start", payload).status_code == 200

    def material_state() -> tuple[object, ...]:
        with banquet.factory() as db:
            booked = db.get(BanquetBooking, booking_id)
            assert booked is not None and booked.allocation_id is not None
            allocation = db.get(BanquetAllocation, booked.allocation_id)
            assert allocation is not None
            audit_count = db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.target_id.in_((str(booked.id), str(allocation.id))),
                )
            )
            return (
                booked.status,
                booked.hall_id,
                booked.start_at,
                booked.end_at,
                booked.actual_start_at,
                booked.actual_end_at,
                allocation.hall_id,
                allocation.effective_range,
                audit_count,
            )

    before = material_state()
    key = uuid.uuid4().hex

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Synthetic audited mutation failure")

    monkeypatch.setattr(bookings, "record_audit", fail)
    assert _send(banquet, f"{path}/{operation}", payload, key=key).status_code == 500
    with banquet.factory() as db:
        assert db.scalar(select(IdempotencyRecord.id).where(IdempotencyRecord.key == key)) is None
    assert material_state() == before
    monkeypatch.setattr(bookings, "record_audit", record_audit)
    assert _send(banquet, f"{path}/{operation}", payload, key=key).status_code == 200
    after = material_state()
    assert before != after
    if operation == "complete":
        assert after[0] == BookingState.COMPLETED


@pytest.mark.postgres
def test_concurrent_room_number_creation_preserves_unique_property_inventory(
    banquet: BanquetFixture,
) -> None:
    with banquet.factory() as db, unit_of_work(db):
        room_type = RoomType(
            hotel_id=banquet.hotel_id,
            code=f"R{uuid.uuid4().hex[:8]}",
            name="Synthetic type",
            base_rate=Decimal("100.00"),
            max_occupancy=2,
        )
        db.add(room_type)
        db.flush()
        type_id = room_type.id
    number = f"Q{uuid.uuid4().hex[:6].upper()}"
    payload = {
        "room_number": number,
        "floor_id": str(banquet.floor_id),
        "room_type_id": str(type_id),
    }
    engine = banquet.factory.kw["bind"]
    assert isinstance(engine, Engine)
    ready = Barrier(2, timeout=40)
    independent_sessions: set[int] = set()

    def at_insert(connection: Any, _cur: Any, statement: str, *_args: Any) -> None:
        if statement.startswith("INSERT INTO rooms "):
            independent_sessions.add(connection.connection.driver_connection.info.backend_pid)
            ready.wait()

    def create_room() -> tuple[int, str]:
        result = banquet.client.post("rooms", json=payload)
        return result.status_code, result.text

    event.listen(engine, "before_cursor_execute", at_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            hits = [pool.submit(create_room), pool.submit(create_room)]
            outcomes = [hit.result(timeout=120) for hit in hits]
    finally:
        event.remove(engine, "before_cursor_execute", at_insert)
    assert len(independent_sessions) == 2
    assert sorted(status for status, _ in outcomes) == [201, 409], outcomes
    with banquet.factory() as db:
        assert (
            db.scalar(select(func.count()).select_from(Room).where(Room.room_number == number)) == 1
        )


@pytest.mark.postgres
def test_concurrent_room_and_multiday_banquet_reservations(banquet: BanquetFixture) -> None:
    inventory = _inventory(banquet)
    with banquet.factory() as db, unit_of_work(db):
        room_type = RoomType(
            hotel_id=banquet.hotel_id,
            code=f"X{uuid.uuid4().hex[:8]}",
            name="Synthetic concurrency suite",
            max_occupancy=2,
            base_rate=Decimal("110.00"),
        )
        guest = Guest(
            hotel_id=banquet.hotel_id,
            full_name="Synthetic concurrent guest",
            normalized_name="synthetic concurrent guest",
        )
        db.add_all([room_type, guest])
        db.flush()
        room = Room(
            hotel_id=banquet.hotel_id,
            floor_id=banquet.floor_id,
            room_type_id=room_type.id,
            room_number=f"X{uuid.uuid4().hex[:8]}",
        )
        db.add(room)
        db.flush()
    first_night = _at(0).astimezone(ZoneInfo("Asia/Kolkata")).date()
    banquet_request = _request(inventory, 0, 3000, setup_minutes=30, cleanup_minutes=45)
    engine = banquet.factory.kw["bind"]
    assert isinstance(engine, Engine)
    ready = Barrier(2, timeout=45)
    sessions: dict[str, int] = {}

    def synchronize_inserts(connection: Any, _cur: Any, statement: str, *_args: Any) -> None:
        for table in ("bookings", "banquet_bookings"):
            if statement.startswith(f"INSERT INTO {table} "):
                sessions[table] = connection.connection.driver_connection.info.backend_pid
                ready.wait()

    event.listen(engine, "before_cursor_execute", synchronize_inserts)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            room_response = pool.submit(
                banquet.client.post,
                "reservations",
                json={
                    "primary_guest_id": str(guest.id),
                    "room_id": str(room.id),
                    "check_in_date": first_night.isoformat(),
                    "check_out_date": (first_night + timedelta(days=3)).isoformat(),
                },
            )
            hall_response = pool.submit(
                _send, banquet, "banquet/bookings", banquet_request.model_dump(mode="json")
            )
            reserved = room_response.result(timeout=120)
            booked = hall_response.result(timeout=120)
    finally:
        event.remove(engine, "before_cursor_execute", synchronize_inserts)
    assert reserved.status_code == booked.status_code == 201, (reserved.text, booked.text)
    assert len(set(sessions.values())) == 2
    with banquet.factory() as db:
        booking = db.get(Booking, uuid.UUID(reserved.json()["id"]))
        hall_booking = db.get(BanquetBooking, uuid.UUID(booked.json()["id"]))
        assert booking is not None and booking.agreed_nightly_rate == Decimal("110.00")
        assert hall_booking is not None and hall_booking.status == BookingState.CONFIRMED
        allocation = db.get(BanquetAllocation, hall_booking.allocation_id)
        assert allocation is not None
        assert allocation.effective_range.lower == _at(-30)
        assert allocation.effective_range.upper == _at(3045)


@pytest.mark.postgres
def test_legacy_room_totals_are_scoped_to_the_labelled_property_currency(
    banquet: BanquetFixture,
) -> None:
    today = utc_now().astimezone(ZoneInfo("Asia/Kolkata")).date()
    client = banquet.client
    before = Decimal(client.get("reports/collections").json()["net_recorded_collections"])
    with banquet.factory() as db, unit_of_work(db):
        guest = Guest(
            hotel_id=banquet.hotel_id,
            full_name="Synthetic Auditor Guest",
            normalized_name="synthetic auditor guest",
        )
        db.add(guest)
        db.flush()
        for currency, recorded in (("INR", Decimal("31")), ("USD", Decimal("101"))):
            row = Booking(
                hotel_id=banquet.hotel_id,
                booking_reference=f"CUR-{uuid.uuid4().hex[:12]}",
                source=BookingSource.ADVANCE,
                status=BookingStatus.CONFIRMED,
                primary_guest_id=guest.id,
                check_in_date=today + timedelta(days=2),
                check_out_date=today + timedelta(days=3),
                guest_count=1,
                agreed_nightly_rate=Decimal("200.00"),
                expected_amount=Decimal("200.00"),
                currency_code=currency,
            )
            db.add(row)
            db.flush()
            db.add(
                Payment(
                    booking_id=row.id,
                    hotel_id=banquet.hotel_id,
                    amount=recorded,
                    currency_code=currency,
                    method="cash",
                    receipt_reference=f"CUR-{uuid.uuid4().hex}",
                )
            )
    assert (
        Decimal(client.get("reports/collections").json()["net_recorded_collections"]) - before == 31
    )
    overview = client.get("dashboard/overview").json()["financial_summary"]
    assert overview["currency_code"] == "INR"
    assert Decimal(overview["net_collections_today"]) == before + 31
    outstanding = client.get("reports/outstanding-balances").json()
    assert outstanding["currency_code"] == "INR"
    assert all(row["currency_code"] == "INR" for row in outstanding["items"])


@pytest.mark.postgres
def test_combined_dashboard_applies_banquet_and_room_grants_independently(
    banquet: BanquetFixture,
) -> None:
    from stayeasy.modules.accounts.models import (
        Role,
        StaffPermissionOverride,
        StaffRoleAssignment,
        StaffUser,
    )

    now = utc_now()
    identities: dict[str, str] = {}
    with banquet.factory() as db, unit_of_work(db):
        role_id = db.scalar(select(Role.id).where(Role.code == StaffRole.ADMIN.value))
        assert role_id is not None
        for side, permissions in (
            (
                "rooms",
                (Permission.BANQUET_DASHBOARD_READ, Permission.BANQUET_DASHBOARD_FINANCIAL_READ),
            ),
            ("banquet", (Permission.DASHBOARD_READ, Permission.DASHBOARD_FINANCIAL_READ)),
        ):
            staff = StaffUser(
                id=uuid.uuid4(),
                role=StaffRole.ADMIN,
                full_name="Synthetic delegated administrator",
                email=f"dashboard-{side}-{uuid.uuid4().hex}@example.invalid",
                password_hash="test-only",
            )
            db.add(staff)
            db.flush()
            db.add(StaffRoleAssignment(staff_user_id=staff.id, role_id=role_id, assigned_at=now))
            db.add_all(
                StaffPermissionOverride(
                    staff_user_id=staff.id,
                    permission=permission.value,
                    effect="deny",
                )
                for permission in permissions
            )
            token = generate_opaque_token()
            db.add(
                StaffSession(
                    staff_user_id=staff.id,
                    token_hash=hash_opaque_token(token),
                    created_at=now,
                    expires_at=now + timedelta(minutes=15),
                )
            )
            identities[side] = token
    for side, token in identities.items():
        other = "banquet" if side == "rooms" else "rooms"
        response = banquet.client.get(
            "dashboard/combined", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        result = response.json()
        assert result[side] is not None and result[other] is None
        for currency in result["financial_by_currency"]:
            assert currency["combined_net_collections"] is None
            assert currency["combined_known_outstanding"] is None
            hidden = "banquet" if side == "rooms" else "room"
            assert currency[f"{hidden}_net_collections"] is None
            assert currency[f"{hidden}_known_outstanding"] is None


@pytest.mark.postgres
def test_legacy_room_day_defaults_to_the_persisted_property_timezone(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instant = datetime(2027, 1, 1, 22, tzinfo=UTC)
    app = banquet.client.app
    assert isinstance(app, FastAPI)
    settings = Settings(env="test", database_url=None, hotel_timezone="UTC")
    monkeypatch.setattr(
        app, "dependency_overrides", app.dependency_overrides | {get_settings: lambda: settings}
    )
    monkeypatch.setattr(room_reports, "utc_now", lambda: instant)
    response = banquet.client.get("reports/daily")
    assert response.status_code == 200
    assert response.json()["report_date"] == "2027-01-02"
    assert response.json()["timezone"] == "Asia/Kolkata"
