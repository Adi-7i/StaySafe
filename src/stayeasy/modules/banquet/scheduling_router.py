"""Availability, blocked intervals, and authorized dated maintenance operations."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet import allocations, availability
from stayeasy.modules.banquet.allocation_models import AllocationCategory
from stayeasy.modules.banquet.allocation_schemas import (
    AllocationHistoryEntry,
    AllocationQuery,
    AllocationSummary,
    AvailabilityQuery,
    AvailabilityResponse,
    MaintenanceCreate,
    MaintenancePatch,
    MaintenanceResponse,
)
from stayeasy.modules.banquet.mutations import IdempotencyKey, perform_mutation
from stayeasy.modules.banquet.schemas import ReasonRequest

router = APIRouter(prefix="/banquet", tags=["Banquet scheduling"])

MaintenanceReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_MAINTENANCE_READ))
]
MaintenanceEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_MAINTENANCE_MANAGE))
]
AllocationFilters = Annotated[AllocationQuery, Query()]
_require_maintenance_read = require_permissions(Permission.BANQUET_MAINTENANCE_READ)
_require_history_read = require_permissions(Permission.BANQUET_ALLOCATION_HISTORY_READ)


@router.get("/availability", summary="Search banquet hall availability")
def search_availability(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_AVAILABILITY_READ))
    ],
    filters: Annotated[AvailabilityQuery, Query()],
) -> AvailabilityResponse:
    return availability.search_availability(db, filters)


@router.get("/halls/{hall_id}/maintenance", summary="List dated maintenance blocks")
def list_maintenance(
    request: Request,
    db: DbSession,
    actor: MaintenanceReader,
    hall_id: uuid.UUID,
    filters: AllocationFilters,
) -> PageResponse[MaintenanceResponse]:
    if filters.include_released:
        _require_history_read(request, actor, db)
    return availability.list_maintenance(db, hall_id, filters)


@router.post(
    "/halls/{hall_id}/maintenance",
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a maintenance block",
)
def create_maintenance(
    db: DbSession,
    actor: MaintenanceEditor,
    hall_id: uuid.UUID,
    payload: MaintenanceCreate,
    key: IdempotencyKey,
) -> MaintenanceResponse:
    return perform_mutation(
        db,
        actor,
        key,
        "maint:create",
        hall_id,
        payload,
        MaintenanceResponse,
        lambda: allocations.maintenance_response(
            allocations.create_maintenance(db, hall_id, payload, actor)
        ),
        response_status=201,
    )


@router.get("/maintenance/{allocation_id}", summary="Get a dated maintenance block")
def get_maintenance(
    request: Request,
    db: DbSession,
    actor: MaintenanceReader,
    allocation_id: uuid.UUID,
) -> MaintenanceResponse:
    record = allocations.get_allocation(db, allocation_id, category=AllocationCategory.MAINTENANCE)
    if not record.is_blocking:
        _require_history_read(request, actor, db)
    return allocations.maintenance_response(record)


@router.patch("/maintenance/{allocation_id}", summary="Modify a dated maintenance block")
def modify_maintenance(
    db: DbSession,
    actor: MaintenanceEditor,
    allocation_id: uuid.UUID,
    payload: MaintenancePatch,
    key: IdempotencyKey,
) -> MaintenanceResponse:
    return perform_mutation(
        db,
        actor,
        key,
        "maint:modify",
        allocation_id,
        payload,
        MaintenanceResponse,
        lambda: allocations.maintenance_response(
            allocations.modify_maintenance(db, allocation_id, payload, actor)
        ),
    )


@router.post("/maintenance/{allocation_id}/cancel", summary="Release a dated maintenance block")
def release_maintenance(
    db: DbSession,
    actor: MaintenanceEditor,
    allocation_id: uuid.UUID,
    payload: ReasonRequest,
    key: IdempotencyKey,
) -> MaintenanceResponse:
    return perform_mutation(
        db,
        actor,
        key,
        "maint:release",
        allocation_id,
        payload,
        MaintenanceResponse,
        lambda: allocations.maintenance_response(
            allocations.release_allocation(
                db,
                allocation_id,
                actor,
                reason=payload.reason,
                category=AllocationCategory.MAINTENANCE,
            )
        ),
    )


@router.get("/halls/{hall_id}/allocations", summary="List occupied hall intervals")
def list_hall_allocations(
    request: Request,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_ALLOCATIONS_READ))
    ],
    hall_id: uuid.UUID,
    filters: AllocationFilters,
) -> PageResponse[AllocationSummary]:
    if filters.include_released:
        _require_history_read(request, actor, db)
    return availability.list_allocations(db, hall_id, filters)


@router.get("/allocations/{allocation_id}/history", summary="Read allocation history")
def get_allocation_history(
    request: Request,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor,
        Depends(
            require_permissions(
                Permission.BANQUET_ALLOCATIONS_READ, Permission.BANQUET_ALLOCATION_HISTORY_READ
            )
        ),
    ],
    allocation_id: uuid.UUID,
    page: Annotated[PageParams, Query()],
) -> PageResponse[AllocationHistoryEntry]:
    allocation = allocations.get_allocation(db, allocation_id)
    if allocation.category == AllocationCategory.MAINTENANCE:
        _require_maintenance_read(request, actor, db)
    return availability.allocation_history(db, allocation, page)
