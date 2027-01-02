"""HTTP routes for operational, financial, and occupancy reports."""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import PaymentMethod
from stayeasy.core.time import BusinessDate
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.reports.schemas import (
    CheckInReportResponse,
    CheckOutReportResponse,
    CollectionsReportResponse,
    DailyReportResponse,
    OccupancySummaryResponse,
    OutstandingBalanceReportResponse,
    PendingBalancesReportResponse,
    ReservationSummaryReportResponse,
)
from stayeasy.modules.reports.service import (
    build_check_ins_report,
    build_check_outs_report,
    build_collections_report,
    build_daily_report,
    build_occupancy_summary,
    build_outstanding_balances_report,
    build_pending_balances_report,
    build_reservations_summary_report,
)

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get(
    "/daily",
    response_model=DailyReportResponse,
    summary="Daily check-in, check-out, and collections report (legacy)",
)
def read_daily_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor,
        Depends(
            require_permissions(
                Permission.REPORTS_READ,
                Permission.REPORTS_COLLECTIONS_READ,
            )
        ),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    report_date: BusinessDate | None = Query(default=None, alias="date"),
) -> DailyReportResponse:
    return build_daily_report(db, report_date=report_date, settings=settings)


@router.get(
    "/pending-balances",
    response_model=PendingBalancesReportResponse,
    summary="Pending balances report (legacy)",
)
def read_pending_balances_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor,
        Depends(
            require_permissions(
                Permission.REPORTS_READ,
                Permission.REPORTS_OUTSTANDING_READ,
            )
        ),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PendingBalancesReportResponse:
    return build_pending_balances_report(db, settings=settings)


@router.get(
    "/occupancy",
    response_model=OccupancySummaryResponse,
    summary="Booking and room occupancy summary",
)
def read_occupancy_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_OCCUPANCY_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    from_date: date = Query(...),
    to_date: date = Query(...),
) -> OccupancySummaryResponse:
    return build_occupancy_summary(db, from_date=from_date, to_date=to_date, settings=settings)


@router.get(
    "/check-ins",
    response_model=CheckInReportResponse,
    summary="Actual check-ins report for hotel-local date or range",
)
def read_check_ins_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_ARRIVALS_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    from_date: BusinessDate | None = Query(default=None),
    to_date: BusinessDate | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> CheckInReportResponse:
    return build_check_ins_report(
        db, from_date=from_date, to_date=to_date, settings=settings, limit=limit, offset=offset
    )


@router.get(
    "/check-outs",
    response_model=CheckOutReportResponse,
    summary="Actual check-outs report (settlement fields require financial permission)",
)
def read_check_outs_report(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_DEPARTURES_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    from_date: BusinessDate | None = Query(default=None),
    to_date: BusinessDate | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> CheckOutReportResponse:
    include_fin = actor.has_permission(Permission.REPORTS_OUTSTANDING_READ) or actor.has_permission(
        Permission.PAYMENTS_READ
    )
    return build_check_outs_report(
        db,
        from_date=from_date,
        to_date=to_date,
        settings=settings,
        include_financials=include_fin,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/reservations",
    response_model=ReservationSummaryReportResponse,
    summary="Reservation summary separating created-in-period from scheduled arrivals",
)
def read_reservations_summary_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_RESERVATIONS_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    from_date: BusinessDate | None = Query(default=None),
    to_date: BusinessDate | None = Query(default=None),
) -> ReservationSummaryReportResponse:
    return build_reservations_summary_report(
        db, from_date=from_date, to_date=to_date, settings=settings
    )


@router.get(
    "/collections",
    response_model=CollectionsReportResponse,
    summary="Daily collections report separating receipts, refunds, and reversals",
)
def read_collections_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_COLLECTIONS_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    from_date: BusinessDate | None = Query(default=None),
    to_date: BusinessDate | None = Query(default=None),
    method: PaymentMethod | None = Query(default=None),
    recorded_by_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> CollectionsReportResponse:
    return build_collections_report(
        db,
        from_date=from_date,
        to_date=to_date,
        settings=settings,
        payment_method=method,
        recorded_by_id=recorded_by_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/outstanding-balances",
    response_model=OutstandingBalanceReportResponse,
    summary="Authoritative live outstanding and overpayment credit balances report",
)
def read_outstanding_balances_report(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.REPORTS_OUTSTANDING_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    scope: Literal["all", "active_stays", "future_reservations", "completed_stays"] = Query(
        default="all"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> OutstandingBalanceReportResponse:
    return build_outstanding_balances_report(
        db,
        settings=settings,
        scope=scope,
        limit=limit,
        offset=offset,
    )
