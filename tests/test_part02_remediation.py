"""Regression tests for the Part 02 banquet remediation that need no database."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from tests.conftest import DummySession, make_actor

from stayeasy.core.constants import StaffRole
from stayeasy.core.exceptions import BadRequestError
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.banquet import booking_router
from stayeasy.modules.banquet.allocation_schemas import AvailabilityQuery
from stayeasy.modules.banquet.booking_schemas import BookingDetail
from stayeasy.modules.banquet.financial_schemas import PaymentRequest
from stayeasy.modules.banquet.operating_hours import opening_windows
from stayeasy.modules.banquet.reporting.periods import resolve_period
from stayeasy.modules.banquet.reporting.schemas import PeriodQuery
from stayeasy.modules.banquet.scheduling import build_schedule
from stayeasy.modules.banquet.schemas import ReasonRequest


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("9999-12-31T20:00:00Z", "9999-12-31T22:00:00Z"),
        ("0001-01-01T05:00:00Z", "0001-01-01T06:00:00Z"),
    ],
)
def test_windows_that_overflow_local_time_are_rejected(start: str, end: str) -> None:
    with pytest.raises(ValidationError):
        AvailabilityQuery.model_validate({"start_at": start, "end_at": end})
    with pytest.raises(ValidationError):
        PeriodQuery.model_validate({"period": "custom", "start_at": start, "end_at": end})


@pytest.mark.parametrize("day", ["0001-01-02", "9999-12-30"])
def test_reporting_dates_near_the_limits_are_rejected(day: str) -> None:
    now = datetime(2030, 1, 1, tzinfo=UTC)
    with pytest.raises(BadRequestError):
        resolve_period(PeriodQuery.model_validate({"date": day}), "Asia/Kolkata", now)


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
def test_every_accepted_window_supports_hall_opening_hours(zone: str) -> None:
    latest = datetime.max.replace(tzinfo=UTC) - timedelta(days=3)
    earliest = datetime.min.replace(tzinfo=UTC) + timedelta(days=3)
    for start in (latest - timedelta(hours=1), earliest):
        window = build_schedule(start, start + timedelta(hours=1))
        opening_windows(window.start_at, window.end_at, zone, 1439, 1439)


def test_receipt_rejects_an_implausible_transaction_year() -> None:
    receipt = {"amount": "1.00", "method": "cash", "currency_code": "INR"}
    with pytest.raises(ValidationError):
        PaymentRequest.model_validate(receipt | {"occurred_at": "0001-01-01T10:00:00Z"})
    PaymentRequest.model_validate(receipt | {"occurred_at": "2026-01-01T10:00:00Z"})


def test_replayed_booking_hides_settlement_after_access_is_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def replay(*_args: object, **_kwargs: object) -> BookingDetail:
        return BookingDetail.model_construct(financial_settlement="paid")

    def unused() -> Any:
        raise AssertionError("A replay must not repeat the operation.")

    monkeypatch.setattr(booking_router, "perform_mutation", replay)
    denied = {Permission.BANQUET_FINANCIAL_READ}
    for actor, expected in (
        (make_actor(StaffRole.MANAGER), "paid"),
        (make_actor(StaffRole.MANAGER, denied_permissions=denied), "unknown"),
    ):
        result = booking_router._change_booking(
            DummySession(),  # type: ignore[arg-type]
            actor,
            "synthetic-key",
            "book:complete",
            uuid.uuid4(),
            ReasonRequest(reason="Synthetic completion"),
            unused,
        )
        assert result.financial_settlement == expected
