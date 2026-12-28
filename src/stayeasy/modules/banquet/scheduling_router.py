"""Availability, blocked intervals, and authorized dated maintenance operations."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy.exc import IntegrityError

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import ConflictError
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet import allocations, availability
from stayeasy.modules.banquet.allocation_models import AllocationCategory, BanquetAllocation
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
from stayeasy.modules.banquet.schemas import ReasonRequest, RequestModel
from stayeasy.modules.payments.idempotency import compute_request_hash, find_operation_replay
from stayeasy.modules.payments.models import IdempotencyRecord

router = APIRouter(prefix="/banquet", tags=["Banquet scheduling"])

MaintenanceReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_MAINTENANCE_READ))
]
MaintenanceEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_MAINTENANCE_MANAGE))
]
AllocationFilters = Annotated[AllocationQuery, Query()]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")
]
_require_maintenance_read = require_permissions(Permission.BANQUET_MAINTENANCE_READ)
_require_history_read = require_permissions(Permission.BANQUET_ALLOCATION_HISTORY_READ)


def _maintenance_write(
    db: DbSession,
    actor: AuthenticatedActor,
    key: str,
    operation: str,
    target_id: uuid.UUID,
    payload: RequestModel,
    action: Callable[[], BanquetAllocation],
    *,
    response_status: int = 200,
) -> MaintenanceResponse:
    scope = f"banquet:maint:{operation}:{actor.user_id}"
    request_hash = compute_request_hash(
        {
            "target_id": str(target_id),
            "payload": payload.model_dump(mode="json", exclude_unset=True),
        }
    )
    try:
        with unit_of_work(db):
            replay = find_operation_replay(db, scope=scope, key=key, request_hash=request_hash)
            if replay is not None:
                return MaintenanceResponse.model_validate(replay.response_body)
            result = allocations.maintenance_response(action())
            db.add(
                IdempotencyRecord(
                    scope=scope,
                    key=key,
                    request_hash=request_hash,
                    response_status=response_status,
                    response_body=result.model_dump(mode="json"),
                    created_by_id=actor.user_id,
                )
            )
            return result
    except (ConflictError, IntegrityError) as exc:
        # A concurrent winner can commit while this operation waits on a hall or row lock.
        if isinstance(exc, IntegrityError) and (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            != "uq_idempotency_scope_key"
        ):
            raise
        replay = find_operation_replay(db, scope=scope, key=key, request_hash=request_hash)
        if replay is None:
            raise
        return MaintenanceResponse.model_validate(replay.response_body)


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
    return _maintenance_write(
        db,
        actor,
        key,
        "create",
        hall_id,
        payload,
        lambda: allocations.create_maintenance(db, hall_id, payload, actor),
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
    return _maintenance_write(
        db,
        actor,
        key,
        "modify",
        allocation_id,
        payload,
        lambda: allocations.modify_maintenance(db, allocation_id, payload, actor),
    )


@router.post("/maintenance/{allocation_id}/cancel", summary="Release a dated maintenance block")
def release_maintenance(
    db: DbSession,
    actor: MaintenanceEditor,
    allocation_id: uuid.UUID,
    payload: ReasonRequest,
    key: IdempotencyKey,
) -> MaintenanceResponse:
    return _maintenance_write(
        db,
        actor,
        key,
        "release",
        allocation_id,
        payload,
        lambda: allocations.release_allocation(
            db, allocation_id, actor, reason=payload.reason, category=AllocationCategory.MAINTENANCE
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
