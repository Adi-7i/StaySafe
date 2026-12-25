"""Phase 10 unit, validation, RBAC, timezone, and OpenAPI tests for Dashboard, Search & Reports."""

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.core.exceptions import BadRequestError
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.dashboard.schemas import (
    DashboardFinancialSummary,
    DashboardOverviewResponse,
    GlobalSearchRequest,
    ReservationStaySearchRequest,
)
from stayeasy.modules.dashboard.service import hotel_day_bounds_utc, safe_percent
from stayeasy.modules.reports.service import _validate_report_range


def test_safe_percent_and_hotel_timezone_bounds() -> None:
    assert safe_percent(0, 0) == Decimal("0.00")
    assert safe_percent(3, 0) == Decimal("0.00")
    assert safe_percent(1, 3) == Decimal("33.33")
    assert safe_percent(2, 4) == Decimal("50.00")

    start_utc, end_utc = hotel_day_bounds_utc(date(2026, 12, 31), "Asia/Kolkata")
    assert start_utc == datetime(2026, 12, 30, 18, 30, tzinfo=UTC)
    assert end_utc == datetime(2026, 12, 31, 18, 30, tzinfo=UTC)


def test_report_and_search_input_validation() -> None:
    with pytest.raises(BadRequestError):
        _validate_report_range(date(2026, 12, 20), date(2026, 12, 19))
    with pytest.raises(BadRequestError):
        _validate_report_range(date(2025, 1, 1), date(2026, 6, 1))
    _validate_report_range(date(2026, 12, 1), date(2026, 12, 31))

    with pytest.raises(ValidationError):
        ReservationStaySearchRequest(
            arrival_from=date(2026, 12, 20),
            arrival_to=date(2026, 12, 10),
        )
    with pytest.raises(ValidationError):
        ReservationStaySearchRequest(
            departure_from=date(2026, 12, 20),
            departure_to=date(2026, 12, 10),
        )
    with pytest.raises(ValidationError):
        GlobalSearchRequest(query="")
    with pytest.raises(ValidationError):
        GlobalSearchRequest(query="test", limit_per_entity=100)


def test_phase10_permissions_and_financial_gating(test_settings: Settings) -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    for op_perm in (
        Permission.DASHBOARD_READ,
        Permission.SEARCH_GUESTS,
        Permission.SEARCH_RESERVATIONS,
        Permission.SEARCH_STAYS,
        Permission.REPORTS_ARRIVALS_READ,
        Permission.REPORTS_DEPARTURES_READ,
    ):
        assert op_perm in rec and op_perm in mgr and op_perm in adm

    for fin_perm in (
        Permission.DASHBOARD_FINANCIAL_READ,
        Permission.REPORTS_OCCUPANCY_READ,
        Permission.REPORTS_RESERVATIONS_READ,
        Permission.REPORTS_COLLECTIONS_READ,
        Permission.REPORTS_OUTSTANDING_READ,
    ):
        assert fin_perm not in rec
        assert fin_perm in mgr and fin_perm in adm

    app = create_app(test_settings)
    rec_actor = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: rec_actor

    with TestClient(app) as client:
        for path in (
            "/api/v1/reports/collections",
            "/api/v1/reports/outstanding-balances",
            "/api/v1/reports/reservations",
        ):
            denied = client.get(path)
            assert denied.status_code == 403, f"Expected 403 on {path}"
            assert denied.json()["error"]["code"] == "insufficient_permissions"

    # Receptionist with all search perms revoked gets 403 on POST /search
    no_search_actor = make_actor(
        StaffRole.RECEPTIONIST,
        denied_permissions={
            Permission.SEARCH_GUESTS,
            Permission.SEARCH_RESERVATIONS,
            Permission.SEARCH_STAYS,
            Permission.ROOMS_READ,
        },
    )
    app.dependency_overrides[get_current_actor] = lambda: no_search_actor
    with TestClient(app) as client:
        denied_search = client.post("/api/v1/search", json={"query": "101"})
        assert denied_search.status_code == 403

    # Verify DashboardOverviewResponse carries optional financial summary cleanly
    sample = DashboardOverviewResponse(
        as_of=datetime(2026, 12, 25, 10, 0, tzinfo=UTC),
        hotel_date=date(2026, 12, 25),
        hotel_timezone="Asia/Kolkata",
        total_rooms=0,
        active_rooms=0,
        inactive_rooms=0,
        occupied_rooms=0,
        reserved_not_occupied_rooms=0,
        available_today_rooms=0,
        cleaning_rooms=0,
        maintenance_rooms=0,
        expected_arrivals_today=0,
        completed_check_ins_today=0,
        expected_departures_today=0,
        completed_check_outs_today=0,
        in_house_guests_count=0,
        overdue_departures_count=0,
        physical_occupancy_numerator=0,
        physical_occupancy_denominator=0,
        physical_occupancy_percent=Decimal("0.00"),
        financial_summary=DashboardFinancialSummary(
            currency_code="INR",
            gross_receipts_today=Decimal("1000.00"),
            completed_refunds_today=Decimal("0.00"),
            payment_reversals_today=Decimal("0.00"),
            net_collections_today=Decimal("1000.00"),
            transactions_count_today=1,
        ),
    )
    assert sample.financial_summary is not None
    app.dependency_overrides[get_current_actor] = lambda: make_actor(StaffRole.MANAGER)
    with (
        patch("stayeasy.modules.dashboard.router.get_dashboard_overview", return_value=sample),
        TestClient(app) as client,
    ):
        ok = client.get("/api/v1/dashboard/overview")
        assert ok.status_code == 200
        assert ok.json()["financial_summary"]["net_collections_today"] == "1000.00"


def test_openapi_exposes_phase10_routes(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        paths = set(client.get("/openapi.json").json()["paths"].keys())
    expected = {
        "/api/v1/dashboard/overview",
        "/api/v1/dashboard/floors",
        "/api/v1/dashboard/availability",
        "/api/v1/dashboard/occupancy",
        "/api/v1/dashboard/summary",
        "/api/v1/search",
        "/api/v1/search/reservations",
        "/api/v1/reports/check-ins",
        "/api/v1/reports/check-outs",
        "/api/v1/reports/reservations",
        "/api/v1/reports/collections",
        "/api/v1/reports/outstanding-balances",
        "/api/v1/reports/occupancy",
        "/api/v1/reports/daily",
        "/api/v1/reports/pending-balances",
    }
    assert not (expected - paths), f"Missing Phase 10 routes: {sorted(expected - paths)}"
