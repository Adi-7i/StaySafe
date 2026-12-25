"""HTTP routes for operational, financial, and occupancy reports."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.reports.schemas import (
    DailyReportResponse,
    OccupancySummaryResponse,
    PendingBalancesReportResponse,
)
from stayeasy.modules.reports.service import (
    build_daily_report,
    build_occupancy_summary,
    build_pending_balances_report,
)

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get(
    "/daily",
    response_model=DailyReportResponse,
    summary="Daily check-in, check-out, and collections report",
)
def read_daily_report(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_VIEW))],
    settings: Annotated[Settings, Depends(get_settings)],
    report_date: date | None = Query(default=None, alias="date"),
) -> DailyReportResponse:
    target = report_date or to_hotel_date(utc_now(), settings.hotel_timezone)
    return build_daily_report(db, report_date=target, settings=settings)


@router.get(
    "/pending-balances",
    response_model=PendingBalancesReportResponse,
    summary="Pending balances report",
)
def read_pending_balances_report(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_VIEW))],
) -> PendingBalancesReportResponse:
    return build_pending_balances_report(db)


@router.get(
    "/occupancy",
    response_model=OccupancySummaryResponse,
    summary="Booking and room occupancy summary",
)
def read_occupancy_report(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_VIEW))],
    from_date: date = Query(...),
    to_date: date = Query(...),
) -> OccupancySummaryResponse:
    return build_occupancy_summary(db, from_date=from_date, to_date=to_date)
