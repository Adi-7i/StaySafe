"""B04 customer, agreement, lifecycle and concurrency tests in run-owned PostgreSQL."""

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from tests.test_postgres_banquet import BanquetFixture, _body
from tests.test_postgres_banquet import banquet_fixture as banquet_fixture
from tests.test_postgres_banquet_scheduling import _assert_no_conflicts, _hall, _staff

from stayeasy.core.constants import StaffRole
from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import ConflictError
from stayeasy.core.time import utc_now
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet import allocations, availability, bookings, customers, occupancy
from stayeasy.modules.banquet.allocation_models import BanquetAllocation, BanquetReservation
from stayeasy.modules.banquet.allocation_schemas import MaintenanceCreate
from stayeasy.modules.banquet.booking_models import (
    BOOKING_AUDIT_TARGET,
    BanquetBooking,
    BookingState,
)
from stayeasy.modules.banquet.booking_schemas import (
    BookingCreate,
    ChangeHallRequest,
    CustomerCreate,
    ExtendRequest,
    RescheduleRequest,
)
from stayeasy.modules.banquet.models import (
    BanquetHall,
    BanquetHallLayout,
    BanquetHallRate,
    ChargingBasis,
    EventType,
    HallCondition,
)
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.payments.models import IdempotencyRecord

pytestmark = pytest.mark.postgres
_BASE = utc_now().astimezone(UTC).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(
    days=21
)


@dataclass(frozen=True)
class Inventory:
    customer: uuid.UUID
    event_type: uuid.UUID
    halls: tuple[uuid.UUID, ...]
    rates: tuple[uuid.UUID, ...]
    layout: uuid.UUID


def _inventory(banquet: BanquetFixture, *, second_capacity: int = 200) -> Inventory:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        customer = customers.create_customer(
            db,
            CustomerCreate.model_validate(
                {
                    "kind": "individual",
                    "primary": {
                        "name": "Synthetic Organizer",
                        "phone": "+12025550146",
                        "email": "booking@example.invalid",
                    },
                }
            ),
            actor,
        )
        event = EventType(
            id=uuid.uuid4(),
            hotel_id=banquet.hotel_id,
            code=uuid.uuid4().hex.upper(),
            name="Synthetic event",
            created_by_id=actor.user_id,
            updated_by_id=actor.user_id,
        )
        halls = [_hall(db, banquet) for _ in range(3)]
        halls[1].max_capacity = second_capacity
        db.add(event)
        db.flush()
        rates = tuple(uuid.uuid4() for _ in halls)
        for hall, rate_id in zip(halls, rates, strict=True):
            db.add(
                BanquetHallRate(
                    id=rate_id,
                    hall_id=hall.id,
                    hotel_id=banquet.hotel_id,
                    charging_basis=ChargingBasis.HOURLY,
                    amount=Decimal("991.07"),
                    currency_code="INR",
                    created_by_id=actor.user_id,
                    updated_by_id=actor.user_id,
                )
            )
        layout_id = uuid.uuid4()
        db.add(
            BanquetHallLayout(
                id=layout_id,
                hall_id=halls[0].id,
                hall_capacity=200,
                max_capacity=95,
                name="Theatre",
                created_by_id=actor.user_id,
                updated_by_id=actor.user_id,
            )
        )
        return Inventory(customer.id, event.id, tuple(hall.id for hall in halls), rates, layout_id)


def _at(minute: int) -> datetime:
    return _BASE + timedelta(minutes=minute)


def _request(
    data: Inventory,
    start: int,
    end: int,
    *,
    hall: int = 0,
    state: BookingState = BookingState.CONFIRMED,
    **extra: object,
) -> BookingCreate:
    return BookingCreate.model_validate(
        {
            "customer_id": data.customer,
            "event_type_id": data.event_type,
            "hall_id": data.halls[hall],
            "rate_id": data.rates[hall],
            "event_name": "Synthetic Conference",
            "source": "DIRECT",
            "guest_count": 80,
            "start_at": _at(start),
            "end_at": _at(end),
            "status": state,
        }
        | extra
    )


def _headers(**extra: str) -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex, **extra}


def _create(banquet: BanquetFixture, request: BookingCreate) -> uuid.UUID:
    with banquet.factory() as db, unit_of_work(db):
        return bookings.create_booking(db, request, _staff(banquet)).id


def _race(
    banquet: BanquetFixture,
    first: Callable[[Session], object],
    second: Callable[[Session], object],
) -> list[str]:
    barrier = Barrier(2, timeout=90)

    def invoke(action: Callable[[Session], object]) -> str:
        with banquet.factory() as db:
            db.connection()
            barrier.wait()
            try:
                with unit_of_work(db):
                    action(db)
            except ConflictError as exc:
                return exc.code
            except IntegrityError as exc:
                if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == (
                    "uq_banquet_bookings_in_progress_hall"
                ):
                    return "postgres_occupancy"
                raise
            return "ok"

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(invoke, first), pool.submit(invoke, second)
        return [a.result(timeout=120), b.result(timeout=120)]


def _clock(patches: pytest.MonkeyPatch, minute: int) -> None:
    for module in (bookings, allocations, availability, occupancy):
        patches.setattr(module, "utc_now", lambda: _at(minute))


def test_customer_registration_reuse_and_protected_search(banquet: BanquetFixture) -> None:
    client = banquet.client
    sample = {
        "name": "Synthetic Linked Person",
        "phone": "+12025550145",
        "email": "linked@example.invalid",
    }
    with banquet.factory() as db, unit_of_work(db):
        person = Guest(
            id=uuid.uuid4(),
            hotel_id=banquet.hotel_id,
            full_name=sample["name"],
            normalized_name=sample["name"].lower(),
            phone=sample["phone"],
            phone_normalized=sample["phone"],
            email=sample["email"],
        )
        db.add(person)
    path = "banquet/customers"
    link = {"kind": "individual", "guest_id": str(person.id)}
    created = _body(client.post(path, json=link, headers=_headers()), 201)
    assert created["display_name"] == sample["name"] and "phone" not in created
    assert client.post(path, json=link, headers=_headers()).status_code == 409

    organization = {
        "kind": "organization",
        "organization_name": "Synthetic Company",
        "primary": sample | {"name": "Synthetic Representative"},
        "alternate": {"name": "Synthetic Alternate", "phone": "+12025550144"},
    }
    company = _body(client.post(path, json=organization, headers=_headers()), 201)
    phones = _body(client.get(path, params={"phone": sample["phone"]}), 200)
    assert {customer["id"] for customer in phones["items"]} >= {created["id"], company["id"]}
    reception = banquet.headers(StaffRole.RECEPTIONIST)
    hidden = _body(client.get(f"{path}/{company['id']}", headers=reception), 200)
    assert hidden["contact"] is None
    assert client.get(path, params={"phone": sample["phone"]}, headers=reception).status_code == 403
    exposed = _body(client.get(f"{path}/{company['id']}"), 200)
    assert exposed["contact"]["alternate"]["phone"] == "+12025550144"
    assert (
        client.patch(
            f"{path}/{created['id']}",
            json={"primary": sample, "reason": "Correct details"},
            headers=_headers(),
        ).status_code
        == 400
    )
    with banquet.factory() as db:
        assert (
            db.scalar(select(func.count()).select_from(Guest).where(Guest.email == sample["email"]))
            == 1
        )


def test_provisional_confirmation_snapshots_and_contact_history(banquet: BanquetFixture) -> None:
    inv = _inventory(banquet)
    client = banquet.client
    request = _request(inv, 100, 160, state=BookingState.PROVISIONAL, layout_id=inv.layout)
    reception = banquet.headers(StaffRole.RECEPTIONIST)
    created = _body(
        client.post(
            "banquet/bookings", json=request.model_dump(mode="json"), headers=_headers() | reception
        ),
        201,
    )
    assert created["status"] == "provisional" and created["allocation_id"] is None
    assert created["agreed_rate"] is None and created["financial_settlement"] == "unknown"
    assert "contact_snapshot" not in created
    path = f"banquet/bookings/{created['id']}"
    response = _body(
        client.get(
            "banquet/availability",
            params={
                "hall_id": str(inv.halls[0]),
                "start_at": _at(100).isoformat(),
                "end_at": _at(160).isoformat(),
            },
        ),
        200,
    )
    assert response["total"] == 1
    assert (
        client.post(f"{path}/confirm", json={}, headers=_headers() | reception).status_code == 403
    )
    headers = _headers()
    confirmed = _body(client.post(f"{path}/confirm", json={}, headers=headers), 200)
    assert confirmed["status"] == "confirmed" and confirmed["allocation_id"] is not None
    assert confirmed["agreed_rate"] == "991.07"
    assert _body(client.post(f"{path}/confirm", json={}, headers=headers), 200) == confirmed
    assert client.post(f"{path}/confirm", json={}, headers=_headers()).status_code == 409

    _body(
        client.patch(
            f"banquet/customers/{inv.customer}",
            json={
                "reason": "Contact updated",
                "primary": {"name": "Updated Organizer", "phone": "+12025550143"},
            },
            headers=_headers(),
        ),
        200,
    )
    assert client.get(f"{path}/contact", headers=reception).status_code == 403
    assert _body(client.get(f"{path}/contact"), 200)["primary"]["name"] == "Synthetic Organizer"
    search = _body(
        client.get(
            "banquet/bookings", params={"customer_name": "synthetic organ", "phone": "+12025550146"}
        ),
        200,
    )
    assert any(row["id"] == created["id"] for row in search["items"])
    assert (
        _body(client.get("banquet/bookings", params={"reference": confirmed["reference"]}), 200)[
            "total"
        ]
        == 1
    )
    assert _body(client.get(f"banquet/customers/{inv.customer}/bookings"), 200)["total"] == 1
    with banquet.factory() as db, unit_of_work(db):
        db.execute(
            update(BanquetHallRate)
            .where(BanquetHallRate.id == inv.rates[0])
            .values(amount=Decimal("1200.10"))
        )
    assert _body(client.get(path), 200)["agreed_rate"] == "991.07"
    history = _body(client.get(f"{path}/history"), 200)
    assert history["total"] == 2
    assert history["items"][0]["actor_id"] == str(banquet.actors[StaffRole.ADMIN])
    assert history["items"][0]["old_values"]["status"] == "provisional"
    assert history["items"][0]["new_values"]["status"] == "confirmed"
    assert "contact_snapshot" not in history["items"][0]["new_values"]


def _hold(banquet: BanquetFixture, hall: uuid.UUID, start: int, end: int) -> uuid.UUID:
    with banquet.factory() as db, unit_of_work(db):
        return allocations.create_maintenance(
            db,
            hall,
            MaintenanceCreate(start_at=_at(start), end_at=_at(end), reason="Synthetic repair"),
            _staff(banquet),
        ).id


def _state(db: Session, booking_id: uuid.UUID) -> tuple[BanquetBooking, BanquetAllocation | None]:
    booking = db.get(BanquetBooking, booking_id)
    assert booking is not None
    return booking, db.get(
        BanquetAllocation, booking.allocation_id
    ) if booking.allocation_id else None


def test_failed_confirmation_and_required_audit_rollback(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = _inventory(banquet)
    draft = _create(banquet, _request(inv, 100, 160, state=BookingState.PROVISIONAL))
    hold = _hold(banquet, inv.halls[0], 110, 140)
    path = f"banquet/bookings/{draft}/confirm"
    client = banquet.client
    blocked = _body(
        client.post(path, json={}, headers=_headers(**{"X-Request-ID": "maintenance-conflict"})),
        409,
    )
    assert blocked["error"]["code"] == "banquet_allocation_conflict"
    assert blocked["error"]["correlation_id"] == "maintenance-conflict"
    assert client.get("banquet/bookings", params={"status": "provisional"}).status_code == 200
    with banquet.factory() as db, unit_of_work(db):
        assert _state(db, draft)[0].status == BookingState.PROVISIONAL
        allocations.release_allocation(db, hold, _staff(banquet), reason="Repair cancelled")

    def fail_audit(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Synthetic booking audit failure")

    creation_headers = _headers()
    direct = _request(inv, 240, 300).model_dump(mode="json")
    confirmation_headers = _headers()
    with banquet.factory() as db:
        owner_count = db.scalar(select(func.count()).select_from(BanquetReservation))
    with monkeypatch.context() as patches:
        patches.setattr(bookings, "record_audit", fail_audit)
        assert client.post(path, json={}, headers=confirmation_headers).status_code == 500
        assert (
            client.post("banquet/bookings", json=direct, headers=creation_headers).status_code
            == 500
        )
    with banquet.factory() as db:
        row, allocation = _state(db, draft)
        assert row.status == BookingState.PROVISIONAL and allocation is None
        assert db.scalar(select(func.count()).select_from(BanquetReservation)) == owner_count
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetAllocation)
                .where(
                    BanquetAllocation.hall_id == inv.halls[0],
                    BanquetAllocation.reservation_id.is_not(None),
                )
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.target_id == str(draft))
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(IdempotencyRecord)
                .where(
                    IdempotencyRecord.key.in_(
                        [
                            creation_headers["Idempotency-Key"],
                            confirmation_headers["Idempotency-Key"],
                        ]
                    )
                )
            )
            == 0
        )
    assert client.post(path, json={}, headers=confirmation_headers).status_code == 200
    assert client.post("banquet/bookings", json=direct, headers=creation_headers).status_code == 201


def test_schedule_capacity_pricing_and_hall_changes(banquet: BanquetFixture) -> None:
    inv = _inventory(banquet, second_capacity=60)
    booking = _create(banquet, _request(inv, 60, 120, cleanup_minutes=10, layout_id=inv.layout))
    _create(banquet, _request(inv, 180, 240))
    client = banquet.client
    path = f"banquet/bookings/{booking}"

    def post(op: str, payload: dict[str, object], status: int) -> dict[str, Any]:
        return _body(client.post(f"{path}/{op}", json=payload, headers=_headers()), status)

    rescheduled = post(
        "reschedule",
        {
            "start_at": _at(85).isoformat(),
            "end_at": _at(145).isoformat(),
            "setup_minutes": 5,
            "cleanup_minutes": 15,
            "reason": "New time agreed",
        },
        200,
    )
    with banquet.factory() as db:
        _, allocation = _state(db, booking)
        assert allocation is not None and allocation.effective_range.lower == _at(80)
        assert allocation.effective_range.upper == _at(160)
    assert (
        post(
            "reschedule",
            {
                "start_at": _at(160).isoformat(),
                "end_at": _at(190).isoformat(),
                "reason": "Conflicting time",
            },
            409,
        )["error"]["code"]
        == "banquet_allocation_conflict"
    )
    assert _body(client.get(path), 200) == rescheduled
    move: dict[str, object] = {
        "hall_id": str(inv.halls[2]),
        "layout_id": None,
        "retain_agreed_rate": True,
        "reason": "Move",
    }
    assert (
        post("change-hall", move | {"hall_id": str(inv.halls[1])}, 409)["error"]["code"]
        == "banquet_capacity_conflict"
    )
    assert (
        post("change-hall", move | {"retain_agreed_rate": False}, 400)["error"]["code"]
        == "banquet_rate_decision_required"
    )
    hold = _hold(banquet, inv.halls[2], 90, 130)
    assert post("change-hall", move, 409)["error"]["code"] == "banquet_allocation_conflict"
    with banquet.factory() as db, unit_of_work(db):
        allocations.release_allocation(db, hold, _staff(banquet), reason="Repair cancelled")
    blocker = _create(banquet, _request(inv, 155, 175, hall=2))
    assert post("change-hall", move, 409)["error"]["code"] == "banquet_allocation_conflict"
    with banquet.factory() as db, unit_of_work(db):
        bookings.cancel_booking(db, blocker, _staff(banquet), reason="Synthetic cancellation")
    moved = post("change-hall", move, 200)
    assert moved["hall_id"] == str(inv.halls[2]) and moved["rate_id"] == str(inv.rates[0])
    assert moved["allocation_id"] == rescheduled["allocation_id"]
    with banquet.factory() as db, unit_of_work(db):
        db.execute(
            update(BanquetHallRate)
            .where(BanquetHallRate.id == inv.rates[0])
            .values(amount=Decimal("1100.13"))
        )
    repriced = post(
        "change-hall",
        {
            "hall_id": str(inv.halls[0]),
            "layout_id": str(inv.layout),
            "rate_id": str(inv.rates[0]),
            "reason": "Accept destination rate",
        },
        200,
    )
    assert repriced["agreed_rate"] == "1100.13"
    assert post("change-hall", move, 200)["agreed_rate"] == "1100.13"
    _create(banquet, _request(inv, 200, 240, hall=2))
    extended = post("extend", {"end_at": _at(170).isoformat(), "reason": "More time"}, 200)
    assert extended["agreed_rate"] == "1100.13"
    assert (
        post("extend", {"end_at": _at(195).isoformat(), "reason": "Conflicting extension"}, 409)[
            "error"
        ]["code"]
        == "banquet_allocation_conflict"
    )
    assert (
        post("extend", {"end_at": _at(165).isoformat(), "reason": "Shorter"}, 400)["error"]["code"]
        == "banquet_invalid_extension"
    )
    with banquet.factory() as db:
        persisted, allocation = _state(db, booking)
        assert persisted.end_at == _at(170)
        assert allocation is not None and allocation.effective_range.upper == _at(185)
    history = _body(client.get(f"{path}/history"), 200)["items"]
    assert history[1]["old_values"]["hall_id"] == str(inv.halls[0])
    assert history[1]["new_values"]["hall_id"] == str(inv.halls[2])
    assert history[2]["old_values"]["agreed_rate"] == "991.07"
    assert history[2]["new_values"]["agreed_rate"] == "1100.13"
    cancelled = post("cancel", {"reason": "Cancelled by organizer"}, 200)
    assert cancelled["status"] == "cancelled" and cancelled["agreed_rate"] == "1100.13"
    with banquet.factory() as db:
        assert _state(db, booking)[1] is not None
        _, allocation = _state(db, booking)
        assert allocation is not None and not allocation.is_blocking


def test_commencement_overrun_completion_and_actual_cleanup(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = _inventory(banquet)
    first = _create(banquet, _request(inv, 120, 150, cleanup_minutes=10))
    second = _create(banquet, _request(inv, 170, 230, cleanup_minutes=15))
    draft = _create(banquet, _request(inv, 120, 150, state=BookingState.PROVISIONAL))
    client = banquet.client

    def act(
        booking: uuid.UUID, action: str, status: int, headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return _body(
            client.post(
                f"banquet/bookings/{booking}/{action}",
                json={"reason": "Synthetic event"},
                headers=headers or _headers(),
            ),
            status,
        )

    _clock(monkeypatch, 115)
    assert act(first, "start", 409)["error"]["code"] == "banquet_start_outside_window"
    _clock(monkeypatch, 120)
    assert act(draft, "start", 409)["error"]["code"] == "banquet_invalid_booking_state"
    with banquet.factory() as db, unit_of_work(db):
        db.execute(
            update(BanquetHall)
            .where(BanquetHall.id == inv.halls[0])
            .values(operational_condition=HallCondition.MAINTENANCE)
        )
    assert act(first, "start", 409)["error"]["code"] == "banquet_hall_not_ready"
    with banquet.factory() as db, unit_of_work(db):
        db.execute(
            update(BanquetHall)
            .where(BanquetHall.id == inv.halls[0])
            .values(operational_condition=HallCondition.READY)
        )
    start_headers = _headers()
    started = act(first, "start", 200, start_headers)
    assert started["actual_start_at"] == started["start_at"]
    assert act(first, "start", 200, start_headers) == started
    assert act(first, "start", 409)["error"]["code"] == "banquet_invalid_booking_state"
    assert act(first, "cancel", 409)["error"]["code"] == "banquet_invalid_booking_state"
    assert (
        _body(
            client.post(
                f"banquet/bookings/{first}/change-hall",
                json={
                    "hall_id": str(inv.halls[1]),
                    "layout_id": None,
                    "retain_agreed_rate": True,
                    "reason": "Active move",
                },
                headers=_headers(),
            ),
            409,
        )["error"]["code"]
        == "banquet_invalid_booking_state"
    )
    assert act(second, "complete", 409)["error"]["code"] == "banquet_invalid_booking_state"
    _clock(monkeypatch, 140)
    extension = _body(
        client.post(
            f"banquet/bookings/{first}/extend",
            json={
                "end_at": _at(155).isoformat(),
                "reason": "Active event extension",
            },
            headers=_headers(),
        ),
        200,
    )
    assert extension["actual_start_at"] == started["actual_start_at"]
    _clock(monkeypatch, 175)
    assert act(second, "start", 409)["error"]["code"] == "banquet_hall_physically_busy"
    hall_query = {
        "hall_id": str(inv.halls[0]),
        "start_at": _at(250).isoformat(),
        "end_at": _at(270).isoformat(),
    }
    assert _body(client.get("banquet/availability", params=hall_query), 200)["total"] == 0
    completion_key = _headers()
    completed = act(first, "complete", 200, completion_key)
    assert completed["status"] == "completed" and completed["financial_settlement"] == "unknown"
    assert completed["cleanup_conflicts"] == 1
    assert datetime.fromisoformat(completed["cleanup_until"]) == _at(185)
    assert datetime.fromisoformat(completed["actual_end_at"]) == _at(175)
    assert completed["end_at"] == extension["end_at"]
    assert act(first, "complete", 200, completion_key) == completed
    assert act(first, "complete", 409)["error"]["code"] == "banquet_invalid_booking_state"
    assert act(second, "start", 409)["error"]["code"] == "banquet_hall_physically_busy"
    _clock(monkeypatch, 185)
    assert act(second, "start", 200)["status"] == "in_progress"
    _clock(monkeypatch, 190)
    early = act(second, "complete", 200)
    assert datetime.fromisoformat(early["cleanup_until"]) == _at(245)
    assert _body(client.get("banquet/availability", params=hall_query), 200)["total"] == 1
    assert act(draft, "cancel", 200)["allocation_id"] is None
    with banquet.factory() as db:
        _, original = _state(db, first)
        assert original is not None and original.effective_range.upper == _at(165)
        assert original.released_at is None
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.target_id == str(first), AuditLog.action == "banquet.booking.completed"
                )
            )
            == 1
        )


@pytest.mark.parametrize("scenario", ["direct", "confirm", "independent"])
def test_concurrent_confirmations_and_direct_bookings(
    banquet: BanquetFixture, scenario: str
) -> None:
    inv = _inventory(banquet)
    actor = _staff(banquet)
    with banquet.factory() as db:
        before = db.scalar(select(func.count()).select_from(BanquetReservation)) or 0
    if scenario == "confirm":
        first = _create(banquet, _request(inv, 60, 120, state=BookingState.PROVISIONAL))
        second = _create(banquet, _request(inv, 90, 150, state=BookingState.PROVISIONAL))
        result = _race(
            banquet,
            lambda db: bookings.confirm_booking(db, first, None, actor),
            lambda db: bookings.confirm_booking(db, second, None, actor),
        )
    else:
        second_hall = 1 if scenario == "independent" else 0
        result = _race(
            banquet,
            lambda db: bookings.create_booking(db, _request(inv, 60, 120), actor),
            lambda db: bookings.create_booking(db, _request(inv, 90, 150, hall=second_hall), actor),
        )
    count = 2 if scenario == "independent" else 1
    assert result.count("ok") == count
    assert result.count("banquet_allocation_conflict") == 2 - count
    with banquet.factory() as db:
        rows = db.scalars(
            select(BanquetBooking).where(BanquetBooking.customer_id == inv.customer)
        ).all()
        assert len(rows) == (2 if scenario == "confirm" else count)
        assert len({row.reference for row in rows}) == len(rows)
        assert sum(row.status == BookingState.CONFIRMED for row in rows) == count
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetAllocation)
                .where(BanquetAllocation.hall_id.in_(inv.halls))
            )
            == count
        )
        assert db.scalar(select(func.count()).select_from(BanquetReservation)) == before + len(rows)
        assert db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.target_type == BOOKING_AUDIT_TARGET,
                AuditLog.target_id.in_([str(row.id) for row in rows]),
            )
        ) == len(rows) + (1 if scenario == "confirm" else 0)


@pytest.mark.parametrize("scenario", ["reschedule", "hall_change", "extend"])
def test_concurrent_booking_amendments_keep_the_losing_agreement(
    banquet: BanquetFixture,
    scenario: str,
) -> None:
    inv = _inventory(banquet)
    actor = _staff(banquet)
    first = _create(banquet, _request(inv, 60, 120))
    second = _create(banquet, _request(inv, 150, 190, hall=1 if scenario == "hall_change" else 0))
    with banquet.factory() as db:
        original_first = _state(db, first)[0]
        original_second = _state(db, second)[0]

    def amend(db: Session, booking_id: uuid.UUID) -> BanquetBooking:
        if scenario == "hall_change":
            # Setup on the second venue conflicts when both seek the same hall.
            return bookings.change_hall(
                db,
                booking_id,
                ChangeHallRequest(
                    hall_id=inv.halls[2], layout_id=None, retain_agreed_rate=True, reason="Move"
                ),
                actor,
            )
        if scenario == "extend":
            new_end = _at(175) if booking_id == first else _at(220)
            return bookings.extend(
                db, booking_id, ExtendRequest(end_at=new_end, reason="Extend"), actor
            )
        return bookings.reschedule(
            db,
            booking_id,
            RescheduleRequest(start_at=_at(240), end_at=_at(300), reason="Reschedule"),
            actor,
        )

    if scenario == "hall_change":
        with banquet.factory() as db, unit_of_work(db):
            bookings.reschedule(
                db,
                second,
                RescheduleRequest(
                    start_at=_at(80), end_at=_at(140), reason="Overlap across different halls"
                ),
                actor,
            )
        with banquet.factory() as db:
            original_second = _state(db, second)[0]
    outcome = _race(
        banquet,
        lambda db: amend(db, first),
        lambda db: amend(db, second),
    )
    assert sorted(outcome) == ["banquet_allocation_conflict", "ok"]
    losing = original_first if outcome[0] != "ok" else original_second
    with banquet.factory() as db:
        row, allocation = _state(db, losing.id)
        assert (row.hall_id, row.start_at, row.end_at, row.agreed_rate) == (
            losing.hall_id,
            losing.start_at,
            losing.end_at,
            losing.agreed_rate,
        )
        assert allocation is not None and allocation.id == losing.allocation_id
        assert allocation.hall_id == losing.hall_id and allocation.is_blocking
        _assert_no_conflicts(db, *inv.halls)


def test_postgres_occupancy_and_booking_allocation_projection(
    banquet: BanquetFixture,
) -> None:
    inv = _inventory(banquet)
    first = _create(banquet, _request(inv, 60, 120))
    second = _create(banquet, _request(inv, 130, 190))
    actor = _staff(banquet)

    def direct_start(db: Session, booking_id: uuid.UUID, minute: int) -> None:
        db.execute(
            update(BanquetBooking)
            .where(BanquetBooking.id == booking_id)
            .values(
                status=BookingState.IN_PROGRESS,
                actual_start_at=_at(minute),
                started_by_id=actor.user_id,
            )
        )

    outcome = _race(
        banquet, lambda db: direct_start(db, first, 60), lambda db: direct_start(db, second, 130)
    )
    assert sorted(outcome) == ["ok", "postgres_occupancy"]
    with banquet.factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetBooking)
                .where(
                    BanquetBooking.hall_id == inv.halls[0],
                    BanquetBooking.status == BookingState.IN_PROGRESS,
                )
            )
            == 1
        )
    loser = second if outcome[0] == "ok" else first
    with banquet.factory() as db:
        with pytest.raises(IntegrityError) as projection, unit_of_work(db):
            db.execute(
                update(BanquetBooking).where(BanquetBooking.id == loser).values(end_at=_at(195))
            )
        assert getattr(projection.value.orig, "sqlstate", None) == "23514"
        assert (
            getattr(getattr(projection.value.orig, "diag", None), "constraint_name", None)
            == "ck_banquet_booking_projection"
        )
        for statement in (
            update(BanquetBooking)
            .where(BanquetBooking.id == loser)
            .values(reference=f"BQT-2030-{uuid.uuid4().hex.upper()}"),
            text("DELETE FROM banquet_bookings WHERE id = :id").bindparams(id=loser),
        ):
            with pytest.raises(DBAPIError) as protected, unit_of_work(db):
                db.execute(statement)
            assert getattr(protected.value.orig, "sqlstate", None) == "42501"


def test_cancellation_races_with_start(
    banquet: BanquetFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    inv = _inventory(banquet)
    target = _create(banquet, _request(inv, 100, 160))
    _clock(monkeypatch, 110)
    actor = _staff(banquet)
    result = _race(
        banquet,
        lambda db: bookings.start_event(db, target, actor, reason="Open doors"),
        lambda db: bookings.cancel_booking(db, target, actor, reason="Cancelled"),
    )
    assert sorted(result) == ["banquet_invalid_booking_state", "ok"]
    with banquet.factory() as db:
        row, allocation = _state(db, target)
        assert allocation is not None
        assert allocation.is_blocking == (row.status == BookingState.IN_PROGRESS)
        assert row.status == (
            BookingState.IN_PROGRESS if result[0] == "ok" else BookingState.CANCELLED
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.target_id == str(target), AuditLog.target_type == BOOKING_AUDIT_TARGET
                )
            )
            == 2
        )


def test_concurrent_retries_create_one_booking_and_one_execution(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = _inventory(banquet)
    client = banquet.client

    def submit_twice(path: str, payload: dict[str, Any], status: int) -> dict[str, Any]:
        barrier = Barrier(2, timeout=45)
        headers = _headers()

        def submit() -> dict[str, Any]:
            barrier.wait()
            return _body(client.post(path, json=payload, headers=headers), status)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(submit), pool.submit(submit)
            result = first.result(timeout=120)
            assert second.result(timeout=120) == result
        if path == "banquet/bookings":
            changed = client.post(
                path, json=payload | {"event_name": "Different event"}, headers=headers
            )
            assert _body(changed, 409)["error"]["code"] == "idempotency_key_reused"
        return result

    created = submit_twice("banquet/bookings", _request(inv, 100, 160).model_dump(mode="json"), 201)
    _clock(monkeypatch, 105)
    started = submit_twice(
        f"banquet/bookings/{created['id']}/start", {"reason": "Synthetic start"}, 200
    )
    assert started["status"] == "in_progress"
    _clock(monkeypatch, 115)
    completed = submit_twice(
        f"banquet/bookings/{created['id']}/complete", {"reason": "Synthetic finish"}, 200
    )
    assert completed["status"] == "completed"
    with banquet.factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetBooking)
                .where(BanquetBooking.customer_id == inv.customer)
            )
            == 1
        )
        actions = db.scalars(
            select(AuditLog.action).where(
                AuditLog.target_id == created["id"], AuditLog.target_type == BOOKING_AUDIT_TARGET
            )
        ).all()
        assert sorted(actions) == [
            "banquet.booking.completed",
            "banquet.booking.created_confirmed",
            "banquet.booking.started",
        ]


def test_booking_rejects_invalid_customer_event_type_layout_and_rate(
    banquet: BanquetFixture,
) -> None:
    inv = _inventory(banquet)
    client = banquet.client
    path = "banquet/bookings"
    request = _request(inv, 60, 120, layout_id=inv.layout).model_dump(mode="json")
    with banquet.factory() as db:
        before = db.scalar(select(func.count()).select_from(BanquetReservation))
    for changes, status, code in (
        ({"customer_id": str(uuid.uuid4())}, 404, "banquet_customer_not_found"),
        ({"event_type_id": str(uuid.uuid4())}, 404, "banquet_event_type_not_found"),
        ({"hall_id": str(inv.halls[2])}, 404, "banquet_layout_not_found"),
        ({"guest_count": 96}, 409, "banquet_capacity_conflict"),
        ({"rate_id": str(inv.rates[2])}, 404, "banquet_rate_not_found"),
    ):
        error = _body(client.post(path, json=request | changes, headers=_headers()), status)[
            "error"
        ]
        assert error["code"] == code
    with banquet.factory() as db, unit_of_work(db):
        db.execute(update(EventType).where(EventType.id == inv.event_type).values(is_active=False))
    error = _body(client.post(path, json=request, headers=_headers()), 409)["error"]
    assert error["code"] == "banquet_event_type_inactive"
    with banquet.factory() as db:
        assert db.scalar(select(func.count()).select_from(BanquetReservation)) == before
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetBooking)
                .where(BanquetBooking.customer_id == inv.customer)
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetAllocation)
                .where(BanquetAllocation.hall_id.in_(inv.halls))
            )
            == 0
        )
