"""HTTP routes for Phase 10 reception dashboard, floor overview, and unified search."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from stayeasy.api.deps import DbSession, get_current_actor, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import OperationalState
from stayeasy.core.time import BusinessDate
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet.reporting.schemas import PeriodQuery
from stayeasy.modules.dashboard.combined import CombinedOverview, combined_overview
from stayeasy.modules.dashboard.schemas import (
    DashboardAvailabilityPayload,
    DashboardFloorsResponse,
    DashboardOccupancyResponse,
    DashboardOverviewResponse,
    GlobalSearchRequest,
    GlobalSearchResponse,
    ReservationStaySearchRequest,
    ReservationStaySearchResponse,
)
from stayeasy.modules.dashboard.service import (
    get_dashboard_availability,
    get_dashboard_floors,
    get_dashboard_occupancy,
    get_dashboard_overview,
    global_search,
    search_reservations_and_stays,
)

router = APIRouter(tags=["Dashboard & Search"])


@router.get(
    "/dashboard/overview",
    response_model=DashboardOverviewResponse,
    summary="Polling-friendly reception dashboard (financial summary gated separately)",
)
def read_dashboard_overview(
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.DASHBOARD_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: BusinessDate | None = Query(default=None, alias="date"),
) -> DashboardOverviewResponse:
    return get_dashboard_overview(db, settings=settings, actor=actor, target_date=target_date)


@router.get(
    "/dashboard/floors",
    response_model=DashboardFloorsResponse,
    summary="Floor-wise operational room overview with occupancy and window filters",
)
def read_dashboard_floors(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.DASHBOARD_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    floor_id: uuid.UUID | None = Query(default=None),
    room_type_id: uuid.UUID | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    operational_state: OperationalState | None = Query(default=None),
    is_occupied: bool | None = Query(default=None),
    check_in_date: BusinessDate | None = Query(default=None),
    check_out_date: BusinessDate | None = Query(default=None),
) -> DashboardFloorsResponse:
    return get_dashboard_floors(
        db,
        settings=settings,
        floor_id=floor_id,
        room_type_id=room_type_id,
        is_active=is_active,
        operational_state=operational_state,
        is_occupied=is_occupied,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
    )


@router.get(
    "/dashboard/availability",
    response_model=DashboardAvailabilityPayload,
    summary="Dashboard availability summary by room type (reuses Phase 07 engine)",
)
def read_dashboard_availability(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.DASHBOARD_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    check_in_date: BusinessDate | None = Query(default=None),
    check_out_date: BusinessDate | None = Query(default=None),
) -> DashboardAvailabilityPayload:
    return get_dashboard_availability(
        db,
        settings=settings,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
    )


@router.get(
    "/dashboard/occupancy",
    response_model=DashboardOccupancyResponse,
    summary="Dashboard live physical occupancy metrics with explicit denominators",
)
def read_dashboard_occupancy(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.DASHBOARD_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: BusinessDate | None = Query(default=None, alias="date"),
) -> DashboardOccupancyResponse:
    return get_dashboard_occupancy(db, settings=settings, target_date=target_date)


@router.post(
    "/search",
    response_model=GlobalSearchResponse,
    summary="Global permission-gated operational search (body-based for privacy)",
)
def run_global_search(
    payload: GlobalSearchRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
) -> GlobalSearchResponse:
    return global_search(db, payload=payload, actor=actor)


@router.post(
    "/search/reservations",
    response_model=ReservationStaySearchResponse,
    summary="Centralized reservation and stay search without join duplication",
)
def run_reservation_stay_search(
    payload: ReservationStaySearchRequest,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor,
        Depends(require_permissions(Permission.SEARCH_RESERVATIONS)),
    ],
) -> ReservationStaySearchResponse:
    return search_reservations_and_stays(db, payload=payload)


@router.get(
    "/dashboard/combined",
    summary="Separate room and banquet operations and compatible financial totals",
)
def read_combined(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.DASHBOARD_COMBINED_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    query: Annotated[PeriodQuery, Query()],
) -> CombinedOverview:
    return combined_overview(db, actor, settings, query)
