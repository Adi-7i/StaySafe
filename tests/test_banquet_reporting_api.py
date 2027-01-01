"""Timezone, permission and bounded-report contracts."""

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.banquet.operating_hours import opening_windows
from stayeasy.modules.banquet.reporting.periods import resolve_period
from stayeasy.modules.banquet.reporting.schemas import PeriodQuery, UpcomingQuery


def test_calendar_local_day_respects_dst_and_custom_period_bounds() -> None:
    query = PeriodQuery(date=date(2027, 3, 14))
    period = resolve_period(query, "America/New_York", datetime(2027, 3, 14, tzinfo=UTC))
    assert period.end_at - period.start_at == timedelta(hours=23)
    long_date = PeriodQuery(period="month", date=date(2027, 10, 20))
    period = resolve_period(long_date, "Europe/London", datetime(2027, 10, 20, tzinfo=UTC))
    assert period.end_at - period.start_at == timedelta(days=31, hours=1)
    with pytest.raises(ValidationError):
        PeriodQuery.model_validate(
            {
                "period": "custom",
                "start_at": "2027-03-14T00:00:00Z",
                "end_at": "2027-04-15T00:00:00Z",
            }
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"view": "starting_soon"},
        {"view": "ending_soon", "minutes": 1441},
        {"view": "tomorrow", "minutes": 15},
        {"view": "today", "date": "2027-04-01"},
    ],
)
def test_upcoming_requires_an_explicit_rolling_horizon(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        UpcomingQuery.model_validate(payload)


def test_finance_search_filter_and_combined_overview_have_independent_grants(
    client: TestClient,
) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_db] = override_db_dependency
    actor = make_actor(
        StaffRole.RECEPTIONIST, denied_permissions={Permission.BANQUET_FINANCIAL_READ}
    )
    app.dependency_overrides[get_current_actor] = lambda: actor
    assert client.post("/api/v1/banquet/search", json={"settlement": "paid"}).status_code == 403
    assert client.get("/api/v1/banquet/dashboard/financial").status_code == 403
    assert client.get("/api/v1/dashboard/combined").status_code == 403
    assert client.get("/api/v1/banquet/calendar?limit=101").status_code == 422
    assert client.get("/api/v1/banquet/calendar?offset=10001").status_code == 422


def test_configured_opening_during_a_spring_forward_gap_matches_booking_clock() -> None:
    start = datetime(2027, 3, 14, 5, tzinfo=UTC)
    end = datetime(2027, 3, 14, 10, tzinfo=UTC)
    assert opening_windows(start, end, "America/New_York", 150, 120) == [
        (datetime(2027, 3, 14, 7, 30, tzinfo=UTC), datetime(2027, 3, 14, 8, 30, tzinfo=UTC))
    ]
