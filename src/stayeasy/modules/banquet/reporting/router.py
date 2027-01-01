"""Protected, read-only banquet reporting endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageResponse
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet.reporting import calendar, finance, halls, operations
from stayeasy.modules.banquet.reporting.periods import resolve_period
from stayeasy.modules.banquet.reporting.schemas import (
    BanquetOverview,
    BookingReport,
    BookingReportQuery,
    CalendarQuery,
    CalendarResponse,
    CollectionsQuery,
    CollectionsReport,
    FinancialOverview,
    HallScheduleQuery,
    HallScheduleResponse,
    OutstandingQuery,
    OutstandingReport,
    OverviewQuery,
    SearchRequest,
    SearchResult,
    UpcomingQuery,
    UtilisationReport,
)
from stayeasy.modules.hotel.service import get_hotel

router = APIRouter(prefix="/banquet", tags=["Banquet reporting"])
CalendarReader = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(
            Permission.BANQUET_CALENDAR_READ,
            Permission.BANQUET_BOOKINGS_READ,
        )
    ),
]
OverviewReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_DASHBOARD_READ))
]
SearchReader = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(
            Permission.BANQUET_SEARCH_READ,
            Permission.BANQUET_BOOKINGS_READ,
        )
    ),
]
FinanceReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_DASHBOARD_FINANCIAL_READ))
]
BookingReportReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_REPORTS_BOOKINGS_READ))
]
UtilisationReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_REPORTS_UTILISATION_READ))
]
CollectionsReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_REPORTS_COLLECTIONS_READ))
]
OutstandingReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_REPORTS_OUTSTANDING_READ))
]
_customer = require_permissions(Permission.BANQUET_CUSTOMERS_READ)
_contact = require_permissions(Permission.BANQUET_CUSTOMERS_CONTACTS_READ)
_balance = require_permissions(Permission.BANQUET_FINANCIAL_READ)


@router.get("/calendar", summary="Calendar of hall bookings, buffers, occupancy and maintenance")
def get_calendar(
    request: Request, db: DbSession, actor: CalendarReader, query: Annotated[CalendarQuery, Query()]
) -> CalendarResponse:
    if query.include_customer:
        _customer(request, actor, db)
    hotel = get_hotel(db)
    period = resolve_period(query, hotel.timezone, utc_now())
    return calendar.calendar_page(db, period, query, calendar.calendar_rows(hotel, period, query))


@router.get("/dashboard/halls", summary="Hall schedules and operating-hour availability")
def hall_schedules(
    db: DbSession, _actor: CalendarReader, query: Annotated[HallScheduleQuery, Query()]
) -> HallScheduleResponse:
    hotel = get_hotel(db)
    return halls.hall_schedules(db, hotel, resolve_period(query, hotel.timezone, utc_now()), query)


@router.get("/dashboard/overview", summary="Live halls and period-specific event metrics")
def overview(
    db: DbSession, _actor: OverviewReader, query: Annotated[OverviewQuery, Query()]
) -> BanquetOverview:
    hotel = get_hotel(db)
    return operations.overview(
        db, hotel, resolve_period(query, hotel.timezone, utc_now()), query.hall_id
    )


@router.get("/dashboard/upcoming-events", summary="Upcoming, ongoing and overrunning event queues")
def upcoming(
    request: Request, db: DbSession, actor: CalendarReader, query: Annotated[UpcomingQuery, Query()]
) -> CalendarResponse:
    if query.include_customer:
        _customer(request, actor, db)
    hotel = get_hotel(db)
    return calendar.upcoming_events(
        db, hotel, resolve_period(query, hotel.timezone, utc_now()), query
    )


@router.post("/search", summary="Search banquet bookings using protected filter inputs")
def search(
    request: Request, db: DbSession, actor: SearchReader, query: SearchRequest
) -> PageResponse[SearchResult]:
    if any(
        v is not None
        for v in (query.customer_name, query.organization_name, query.phone, query.email)
    ):
        _customer(request, actor, db)
    if query.phone is not None or query.email is not None:
        _contact(request, actor, db)
    if query.settlement is not None:
        _balance(request, actor, db)
    return operations.booking_search(db, get_hotel(db), query)


@router.get(
    "/reports/bookings", summary="Count bookings by a selected lifecycle timestamp and grouping"
)
def booking_report(
    request: Request,
    db: DbSession,
    actor: BookingReportReader,
    query: Annotated[BookingReportQuery, Query()],
) -> BookingReport:
    if query.customer_id is not None:
        _customer(request, actor, db)
    hotel = get_hotel(db)
    return operations.booking_report(
        db, hotel, resolve_period(query, hotel.timezone, utc_now()), query
    )


@router.get(
    "/reports/utilisation", summary="Scheduled, buffered and completed-actual hall utilisation"
)
def utilisation(
    db: DbSession, _actor: UtilisationReader, query: Annotated[HallScheduleQuery, Query()]
) -> UtilisationReport:
    hotel = get_hotel(db)
    return halls.utilisation(db, hotel, resolve_period(query, hotel.timezone, utc_now()), query)


@router.get(
    "/dashboard/financial", summary="Currency-specific banquet charges, collections and balances"
)
def financial(
    db: DbSession, _actor: FinanceReader, query: Annotated[OverviewQuery, Query()]
) -> FinancialOverview:
    hotel = get_hotel(db)
    return finance.financial_overview(
        db, hotel, resolve_period(query, hotel.timezone, utc_now()), query.hall_id
    )


@router.get(
    "/reports/collections",
    summary="Recorded receipts, refunds and reversals grouped by currency and method",
)
def collections(
    db: DbSession, _actor: CollectionsReader, query: Annotated[CollectionsQuery, Query()]
) -> CollectionsReport:
    hotel = get_hotel(db)
    return finance.collections_report(
        db, hotel, resolve_period(query, hotel.timezone, utc_now()), query
    )


@router.get(
    "/reports/outstanding-balances",
    summary="Current obligations, customer credits and unavailable balances",
)
def outstanding(
    request: Request,
    db: DbSession,
    actor: OutstandingReader,
    query: Annotated[OutstandingQuery, Query()],
) -> OutstandingReport:
    if query.customer_id is not None:
        _customer(request, actor, db)
    return finance.outstanding_report(
        db,
        get_hotel(db),
        utc_now(),
        query,
        include_customer=actor.has_permission(Permission.BANQUET_CUSTOMERS_READ),
    )
