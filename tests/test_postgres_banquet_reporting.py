"""Read B06 outputs against independent records and expected values on PostgreSQL."""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from tests.test_postgres_banquet import BanquetFixture, _body
from tests.test_postgres_banquet import banquet_fixture as banquet_fixture
from tests.test_postgres_banquet_booking import _at, _clock, _create, _inventory, _request
from tests.test_postgres_banquet_financials import _booking_path, _payment, _reason, _record, _send

from stayeasy.core.constants import BookingSource, BookingStatus, StaffRole
from stayeasy.core.database import unit_of_work
from stayeasy.core.time import utc_now
from stayeasy.modules.banquet.booking_models import BookingState
from stayeasy.modules.banquet.financial_models import BanquetFinancialEntry
from stayeasy.modules.banquet.reporting import router as report_router
from stayeasy.modules.bookings.models import Booking
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.payments.models import Payment

pytestmark = pytest.mark.postgres
_ZONE = ZoneInfo("Asia/Kolkata")


def _custom(first: int, last: int) -> dict[str, str]:
    return {
        "period": "custom",
        "start_at": _at(first).isoformat(),
        "end_at": _at(last).isoformat(),
    }


def _read(banquet: BanquetFixture, endpoint: str, params: Any = None) -> dict[str, Any]:
    return _body(banquet.client.get(endpoint, params=params), 200)


def test_calendar_boundaries_and_hotel_local_periods(banquet: BanquetFixture) -> None:
    inv = _inventory(banquet)
    booked = _create(banquet, _request(inv, 370, 500, setup_minutes=20, cleanup_minutes=25))
    draft = _create(banquet, _request(inv, 410, 460, state=BookingState.PROVISIONAL))
    _create(banquet, _request(inv, 600, 2200, hall=1))
    maintenance = _body(
        _send(
            banquet,
            f"banquet/halls/{inv.halls[2]}/maintenance",
            {
                "start_at": _at(390).isoformat(),
                "end_at": _at(416).isoformat(),
                "reason": "Synthetic inspection",
            },
            role=StaffRole.ADMIN,
        ),
        201,
    )
    hotel_midnight = _at(400).astimezone(_ZONE).date()
    for view in ("day", "week", "month"):
        response = _read(
            banquet,
            "banquet/calendar",
            {
                "period": view,
                "date": hotel_midnight.isoformat(),
                "hall_ids": str(inv.halls[0]),
            },
        )
        rows = {row["id"]: row for row in response["items"]}
        assert set(rows) == {str(booked), str(draft)}
        assert rows[str(draft)]["effective_blocked"] is None
        assert rows[str(draft)]["customer"] is None
        assert datetime.fromisoformat(rows[str(booked)]["setup"]["start_at"]) == _at(350)
        assert datetime.fromisoformat(rows[str(booked)]["cleanup"]["end_at"]) == _at(525)
        local_start = datetime.fromisoformat(response["period"]["start_at"]).astimezone(_ZONE)
        assert local_start.hour == 0
        assert view != "week" or local_start.weekday() == 0
        assert view != "month" or local_start.day == 1
    exact_end = _read(
        banquet, "banquet/calendar", _custom(525, 551) | {"hall_ids": str(inv.halls[0])}
    )
    assert exact_end["items"] == []
    mixed = _read(banquet, "banquet/calendar", _custom(415, 416))
    assert {row["kind"] for row in mixed["items"]} == {"event", "maintenance"}
    assert maintenance["id"] in [row["id"] for row in mixed["items"]]
    assert all("maintenance_reason" not in row for row in mixed["items"])
    page = _read(banquet, "banquet/calendar", _custom(2000, 2300) | {"limit": 1})
    assert page["total"] == 1 and page["items"][0]["hall_id"] == str(inv.halls[1])


def test_hall_hours_maintenance_and_utilisation_denominator(banquet: BanquetFixture) -> None:
    inv = _inventory(banquet)
    hall_id = inv.halls[0]
    report_params = _custom(0, 360) | {"hall_ids": str(hall_id)}
    # Local 18:00 to 22:00 is 12:30 to 16:30 UTC. The custom window is six elapsed hours.
    update = banquet.client.patch(
        f"banquet/halls/{hall_id}",
        json={
            "reason": "Synthetic schedule",
            "operating_open_minute": 1080,
            "operating_duration_minutes": 240,
        },
    )
    assert update.status_code == 200, update.text
    outside = _request(inv, 40, 90, setup_minutes=15).model_dump(mode="json")
    denial = _send(banquet, "banquet/bookings", outside)
    assert (
        denial.status_code == 409
        and denial.json()["error"]["code"] == "banquet_outside_operating_hours"
    )
    _create(banquet, _request(inv, 60, 120, setup_minutes=20, cleanup_minutes=15))
    _body(
        _send(
            banquet,
            f"banquet/halls/{hall_id}/maintenance",
            {
                "start_at": _at(150).isoformat(),
                "end_at": _at(210).isoformat(),
                "reason": "Synthetic closure",
            },
            role=StaffRole.ADMIN,
        ),
        201,
    )
    hall = _read(banquet, "banquet/dashboard/halls", report_params)["items"][0]
    assert Decimal(hall["blocked_hours"]) == Decimal("1.5833") + Decimal("1")
    assert len(hall["available_intervals"]) == 3
    assert datetime.fromisoformat(hall["available_intervals"][0]["start_at"]) == _at(30)
    assert datetime.fromisoformat(hall["available_intervals"][-1]["end_at"]) == _at(270)
    utilization = _read(banquet, "banquet/reports/utilisation", report_params)["items"][0]
    assert Decimal(utilization["eligible_operating_hours"]) == Decimal(3)
    assert Decimal(utilization["scheduled_event_hours"]) == Decimal(1)
    assert Decimal(utilization["maintenance_hours"]) == Decimal(1)
    assert utilization["scheduled_utilisation_pct"] == "33.33"
    assert utilization["effective_utilisation_pct"] == "52.78"
    assert utilization["actual_utilisation_pct"] == "0.00"
    no_capacity = _read(
        banquet, "banquet/reports/utilisation", _custom(280, 330) | {"hall_ids": str(hall_id)}
    )
    assert Decimal(no_capacity["items"][0]["eligible_operating_hours"]) == 0
    assert no_capacity["items"][0]["scheduled_utilisation_pct"] is None


def test_overrun_and_actual_completion_remain_visible(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = _inventory(banquet)
    booked = _create(banquet, _request(inv, 100, 160, cleanup_minutes=10))
    later = _create(banquet, _request(inv, 180, 240))
    _clock(monkeypatch, 125)
    assert (
        _send(
            banquet, f"{_booking_path(booked)}/start", {"reason": "Operational start"}
        ).status_code
        == 200
    )
    _clock(monkeypatch, 190)
    monkeypatch.setattr(report_router, "utc_now", lambda: _at(190))
    assert (
        _send(banquet, f"{_booking_path(later)}/start", {"reason": "Operational start"}).status_code
        == 409
    )
    window = _custom(185, 210) | {"hall_ids": str(inv.halls[0])}
    calendar = _read(banquet, "banquet/calendar", window)
    assert {row["id"]: row["overrunning"] for row in calendar["items"]} == {
        str(booked): True,
        str(later): False,
    }
    assert (
        _read(banquet, "banquet/dashboard/halls", window)["items"][0]["available_intervals"] == []
    )
    assert (
        _read(banquet, "banquet/dashboard/upcoming-events", window | {"view": "overrunning"})[
            "total"
        ]
        == 1
    )
    incomplete = _read(banquet, "banquet/reports/utilisation", window)["items"][0]
    assert (
        incomplete["incomplete_actual_events"] == 1 and incomplete["actual_utilisation_pct"] is None
    )
    assert (
        _send(
            banquet, f"{_booking_path(booked)}/complete", {"reason": "Operational completion"}
        ).status_code
        == 200
    )
    elapsed = _read(
        banquet, "banquet/reports/utilisation", _custom(120, 210) | {"hall_ids": str(inv.halls[0])}
    )["items"][0]
    assert Decimal(elapsed["actual_completed_hours"]) == Decimal("1.0833")
    assert elapsed["actual_utilisation_pct"] == "72.22"


def test_booking_search_history_and_report_apply_permissions(banquet: BanquetFixture) -> None:
    inv = _inventory(banquet)
    booking_a = _create(banquet, _request(inv, 60, 120))
    booking_b = _create(banquet, _request(inv, 130, 160, state=BookingState.PROVISIONAL))
    _record(banquet, booking_a, "75.00")
    _body(_send(banquet, f"{_booking_path(booking_a)}/payments", _payment("25.00")), 201)
    _filter = {
        "event_name": "Synthetic",
        "customer_name": "Organizer",
        "hall_id": str(inv.halls[0]),
    }
    res = _body(
        banquet.client.post("banquet/search", json=_filter | {"limit": 1, "offset": 1}), 200
    )
    assert res["total"] == 2 and res["items"][0]["id"] == str(booking_b)
    res = _body(
        banquet.client.post("banquet/search", json=_filter | {"settlement": "partially_paid"}), 200
    )
    assert res["total"] == 1 and res["items"][0]["id"] == str(booking_a)
    res = _body(banquet.client.post("banquet/search", json={"phone": "+12025550146"}), 200)
    assert all("phone" not in val and "contact_snapshot" not in val for val in res["items"])
    reception = banquet.headers(StaffRole.RECEPTIONIST)
    assert (
        banquet.client.post(
            "banquet/search", headers=reception, json={"phone": "+12025550146"}
        ).status_code
        == 403
    )
    assert banquet.client.get("banquet/reports/collections", headers=reception).status_code == 403
    assert banquet.client.get("dashboard/combined", headers=reception).status_code == 403
    history = _read(
        banquet, f"banquet/customers/{inv.customer}/bookings", {"include_financial": "true"}
    )
    amounts = {row["id"]: row["financial"]["outstanding_balance"] for row in history["items"]}
    assert amounts == {str(booking_a): "50.00", str(booking_b): None}
    result = _read(
        banquet,
        "banquet/reports/bookings",
        _custom(0, 240)
        | {
            "hall_id": str(inv.halls[0]),
            "group_by": "status",
        },
    )
    assert result["bookings_count"] == 2
    assert {group["key"]: group["count"] for group in result["items"]} == {
        "provisional": 1,
        "confirmed": 1,
    }


def test_collections_outstanding_and_combined_currency_separation(banquet: BanquetFixture) -> None:
    before = _read(banquet, "dashboard/combined")
    opening_collections = Decimal(
        next(
            row["combined_net_collections"]
            for row in before["financial_by_currency"]
            if row["currency_code"] == "INR"
        )
    )
    inventory = _inventory(banquet)
    booking = _create(banquet, _request(inventory, 60, 120))
    route = _booking_path(booking)
    _record(banquet, booking, "100.00")
    _body(_send(banquet, f"{route}/discounts", _reason("5.00")), 201)
    receipt = _body(_send(banquet, f"{route}/payments", _payment("40.00", "upi")), 201)["entry"]
    cancelled_receipt = _body(_send(banquet, f"{route}/payments", _payment("15.00", "card")), 201)[
        "entry"
    ]
    _body(
        _send(
            banquet,
            f"banquet/payments/{receipt['id']}/refund",
            _payment("9.00", "cash") | {"reason": "Synthetic refund"},
        ),
        201,
    )
    _body(
        _send(
            banquet,
            f"banquet/payments/{cancelled_receipt['id']}/reverse",
            {"reason": "Synthetic correction"},
        ),
        201,
    )
    window = _read(banquet, "banquet/reports/collections", {"booking_id": str(booking), "limit": 2})
    assert window["total"] == 4 and len(window["items"]) == 2
    assert [
        (row["method"], Decimal(row["net_recorded_collections"])) for row in window["by_method"]
    ] == [
        ("card", Decimal("0.00")),
        ("cash", Decimal("-9.00")),
        ("upi", Decimal("40.00")),
    ]
    assert Decimal(window["totals"][0]["net_recorded_collections"]) == Decimal("31.00")
    outstanding = _read(
        banquet, "banquet/reports/outstanding-balances", {"hall_id": str(inventory.halls[0])}
    )
    assert outstanding["total"] == 1 and outstanding["items"][0]["outstanding_balance"] == "64.00"
    assert outstanding["items"][0]["customer"]["display_name"] == "Synthetic Organizer"
    with banquet.factory() as db:
        raw = db.scalars(
            select(BanquetFinancialEntry.kind).where(
                BanquetFinancialEntry.account_id == uuid.UUID(receipt["account_id"]),
            )
        ).all()
        assert len(raw) == 6

    today = utc_now().astimezone(_ZONE).date()
    with banquet.factory() as db, unit_of_work(db):
        guest = Guest(
            hotel_id=banquet.hotel_id,
            full_name="Synthetic Room Guest",
            normalized_name="synthetic room guest",
            phone="+12025550181",
            phone_normalized="+12025550181",
        )
        db.add(guest)
        db.flush()
        for currency, synthetic in (("INR", "50.00"), ("USD", "10.00")):
            room = Booking(
                hotel_id=banquet.hotel_id,
                booking_reference=f"ROOM-{uuid.uuid4().hex[:10]}",
                primary_guest_id=guest.id,
                source=BookingSource.ADVANCE,
                status=BookingStatus.CONFIRMED,
                check_in_date=today + timedelta(days=1),
                check_out_date=today + timedelta(days=2),
                guest_count=1,
                agreed_nightly_rate=Decimal("100.00"),
                expected_amount=Decimal("100.00"),
                currency_code=currency,
            )
            db.add(room)
            db.flush()
            db.add(
                Payment(
                    hotel_id=banquet.hotel_id,
                    booking_id=room.id,
                    receipt_reference=f"ROOM-{uuid.uuid4().hex}",
                    method="cash",
                    amount=Decimal(synthetic),
                    currency_code=currency,
                )
            )
    combined = _read(banquet, "dashboard/combined")
    per_currency = {val["currency_code"]: val for val in combined["financial_by_currency"]}
    assert Decimal(
        per_currency["INR"]["combined_net_collections"]
    ) == opening_collections + Decimal("81.00")
    assert Decimal(per_currency["USD"]["combined_net_collections"]) == Decimal("10.00")
    assert Decimal(per_currency["USD"]["combined_known_outstanding"]) == Decimal("90.00")
    assert combined["rooms"] is not None and combined["banquet"] is not None


def test_operational_dashboard_counts_and_administrative_closure(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = _inventory(banquet)
    booking = _create(banquet, _request(inv, 60, 120, hall=0))
    _clock(monkeypatch, 65)
    monkeypatch.setattr(report_router, "utc_now", lambda: _at(65))
    _body(
        _send(banquet, f"{_booking_path(booking)}/start", {"reason": "Synthetic commencement"}), 200
    )
    hall_id = inv.halls[0]
    overview = _read(
        banquet, "banquet/dashboard/overview", _custom(60, 120) | {"hall_id": str(hall_id)}
    )
    assert overview["configured_halls"] == 1 and overview["active_halls"] == 1
    assert overview["hosting_halls_now"] == overview["blocked_halls_now"] == 1
    assert overview["in_progress_events"] == 1 and overview["bookable_halls_in_period"] == 0

    other_hall = inv.halls[1]
    response = banquet.client.post(
        f"banquet/halls/{other_hall}/deactivate",
        json={"reason": "Synthetic administrative closure"},
    )
    assert response.status_code == 200
    future = _custom(125, 180) | {"hall_ids": str(other_hall)}
    hall = _read(banquet, "banquet/dashboard/halls", future)["items"][0]
    assert hall["available_intervals"] == [] and hall["availability_basis"] == "hall_not_ready"
    data = _read(banquet, "banquet/reports/utilisation", future)["items"][0]
    assert Decimal(data["eligible_operating_hours"]) == 0
    assert data["scheduled_utilisation_pct"] is None
