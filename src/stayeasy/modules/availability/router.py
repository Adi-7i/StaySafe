"""HTTP routes for room availability search, summary, and dashboard polling."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import ClimateType
from stayeasy.core.time import BusinessDate
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.availability.schemas import (
    AvailabilityResponse,
    AvailabilitySummaryResponse,
    DashboardSummaryResponse,
)
from stayeasy.modules.availability.service import (
    check_availability,
    get_availability_summary,
    get_dashboard_summary,
)

router = APIRouter(tags=["Availability & Dashboard"])


@router.get(
    "/availability/rooms",
    response_model=AvailabilityResponse,
    summary="Check room availability for a date range",
)
@router.get(
    "/availability",
    response_model=AvailabilityResponse,
    summary="Check room availability for a date range (alias)",
)
def read_availability(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    check_in_date: date = Query(...),
    check_out_date: date = Query(...),
    floor_id: uuid.UUID | None = Query(default=None),
    room_type_id: uuid.UUID | None = Query(default=None),
    climate_type: ClimateType | None = Query(default=None),
    min_capacity: int | None = Query(default=None, ge=1, le=20),
    only_ready: bool = Query(default=False),
) -> AvailabilityResponse:
    return check_availability(
        db,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        floor_id=floor_id,
        room_type_id=room_type_id,
        climate_type=climate_type,
        min_capacity=min_capacity,
        only_ready=only_ready,
    )


@router.get(
    "/availability/summary",
    response_model=AvailabilitySummaryResponse,
    summary="Summarize availability counts by room type for a date window",
)
def read_availability_summary(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    check_in_date: date = Query(...),
    check_out_date: date = Query(...),
) -> AvailabilitySummaryResponse:
    return get_availability_summary(
        db,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
    )


@router.get(
    "/dashboard/summary",
    response_model=DashboardSummaryResponse,
    summary="Polling-friendly room overview and daily counts",
)
def read_dashboard_summary(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.DASHBOARD_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: BusinessDate | None = Query(default=None, alias="date"),
) -> DashboardSummaryResponse:
    return get_dashboard_summary(db, settings=settings, target_date=target_date)
