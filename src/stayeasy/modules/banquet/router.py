"""Versioned banquet inventory and configuration endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet import service
from stayeasy.modules.banquet.models import (
    EVENT_TYPE_AUDIT_TARGET,
    HALL_AUDIT_TARGET,
    RATE_AUDIT_TARGET,
)
from stayeasy.modules.banquet.schemas import (
    ConditionUpdate,
    EventTypeCreate,
    EventTypeFilters,
    EventTypePatch,
    EventTypeResponse,
    HallCreate,
    HallFilters,
    HallPatch,
    HallResponse,
    HistoryResponse,
    LayoutCreate,
    LayoutPatch,
    LayoutResponse,
    RateCreate,
    RateFilters,
    RatePatch,
    RateResponse,
    ReasonRequest,
)

router = APIRouter(prefix="/banquet", tags=["Banquet"])

HallReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_HALLS_READ))
]
HallEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_HALLS_UPDATE))
]
RateReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_RATES_READ))
]
RateEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_RATES_MANAGE))
]
EventTypeReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_EVENT_TYPES_READ))
]
EventTypeEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_EVENT_TYPES_MANAGE))
]
PageQuery = Annotated[PageParams, Query()]
_require_rate_read = require_permissions(Permission.BANQUET_RATES_READ)


@router.get("/halls", summary="List banquet halls")
def list_halls(
    request: Request, db: DbSession, actor: HallReader, filters: Annotated[HallFilters, Query()]
) -> PageResponse[HallResponse]:
    if filters.charging_basis is not None:
        _require_rate_read(request, actor, db)
    return service.list_halls(db, filters)


@router.post("/halls", status_code=status.HTTP_201_CREATED, summary="Create a banquet hall")
def create_hall(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_HALLS_CREATE))
    ],
    payload: HallCreate,
) -> HallResponse:
    return HallResponse.model_validate(service.create_hall(db, payload, actor))


@router.get("/halls/{hall_id}", summary="Read a banquet hall")
def read_hall(db: DbSession, _actor: HallReader, hall_id: uuid.UUID) -> HallResponse:
    return HallResponse.model_validate(service.get_hall(db, hall_id))


@router.patch("/halls/{hall_id}", summary="Update banquet hall configuration")
def update_hall(
    db: DbSession, actor: HallEditor, hall_id: uuid.UUID, payload: HallPatch
) -> HallResponse:
    return HallResponse.model_validate(service.update_hall(db, hall_id, payload, actor))


@router.post("/halls/{hall_id}/activate", summary="Activate a banquet hall")
def activate_hall(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_HALLS_ACTIVATE))
    ],
    hall_id: uuid.UUID,
    payload: ReasonRequest,
) -> HallResponse:
    return HallResponse.model_validate(
        service.set_hall_activation(db, hall_id, actor, active=True, reason=payload.reason)
    )


@router.post("/halls/{hall_id}/deactivate", summary="Deactivate a banquet hall")
def deactivate_hall(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_HALLS_DEACTIVATE))
    ],
    hall_id: uuid.UUID,
    payload: ReasonRequest,
) -> HallResponse:
    return HallResponse.model_validate(
        service.set_hall_activation(db, hall_id, actor, active=False, reason=payload.reason)
    )


@router.patch("/halls/{hall_id}/operational-condition", summary="Change current hall condition")
def update_hall_condition(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor,
        Depends(require_permissions(Permission.BANQUET_HALLS_MAINTENANCE_MANAGE)),
    ],
    hall_id: uuid.UUID,
    payload: ConditionUpdate,
) -> HallResponse:
    return HallResponse.model_validate(service.set_hall_condition(db, hall_id, payload, actor))


@router.get("/halls/{hall_id}/layouts", summary="List banquet hall layouts")
def list_layouts(
    db: DbSession, _actor: HallReader, hall_id: uuid.UUID, page: PageQuery
) -> PageResponse[LayoutResponse]:
    return service.list_layouts(db, hall_id, page)


@router.post(
    "/halls/{hall_id}/layouts", status_code=status.HTTP_201_CREATED, summary="Create a hall layout"
)
def create_layout(
    db: DbSession, actor: HallEditor, hall_id: uuid.UUID, payload: LayoutCreate
) -> LayoutResponse:
    return LayoutResponse.model_validate(service.create_layout(db, hall_id, payload, actor))


@router.patch("/halls/{hall_id}/layouts/{layout_id}", summary="Update a hall layout")
def update_layout(
    db: DbSession, actor: HallEditor, hall_id: uuid.UUID, layout_id: uuid.UUID, payload: LayoutPatch
) -> LayoutResponse:
    return LayoutResponse.model_validate(
        service.update_layout(db, hall_id, layout_id, payload, actor)
    )


@router.get("/halls/{hall_id}/rates", summary="List banquet hall rate configurations")
def list_rates(
    db: DbSession, _actor: RateReader, hall_id: uuid.UUID, filters: Annotated[RateFilters, Query()]
) -> PageResponse[RateResponse]:
    return service.list_rates(db, hall_id, filters)


@router.post(
    "/halls/{hall_id}/rates", status_code=status.HTTP_201_CREATED, summary="Configure a hall rate"
)
def create_rate(
    db: DbSession, actor: RateEditor, hall_id: uuid.UUID, payload: RateCreate
) -> RateResponse:
    return RateResponse.model_validate(service.create_rate(db, hall_id, payload, actor))


@router.patch("/halls/{hall_id}/rates/{rate_id}", summary="Update a hall rate")
def update_rate(
    db: DbSession, actor: RateEditor, hall_id: uuid.UUID, rate_id: uuid.UUID, payload: RatePatch
) -> RateResponse:
    return RateResponse.model_validate(service.update_rate(db, hall_id, rate_id, payload, actor))


@router.get("/event-types", summary="List banquet event types")
def list_event_types(
    db: DbSession, _actor: EventTypeReader, filters: Annotated[EventTypeFilters, Query()]
) -> PageResponse[EventTypeResponse]:
    return service.list_event_types(db, filters)


@router.post(
    "/event-types", status_code=status.HTTP_201_CREATED, summary="Create a banquet event type"
)
def create_event_type(
    db: DbSession, actor: EventTypeEditor, payload: EventTypeCreate
) -> EventTypeResponse:
    return EventTypeResponse.model_validate(service.create_event_type(db, payload, actor))


@router.get("/event-types/{event_type_id}", summary="Read a banquet event type")
def read_event_type(
    db: DbSession, _actor: EventTypeReader, event_type_id: uuid.UUID
) -> EventTypeResponse:
    return EventTypeResponse.model_validate(service.get_event_type(db, event_type_id))


@router.patch("/event-types/{event_type_id}", summary="Update a banquet event type")
def update_event_type(
    db: DbSession, actor: EventTypeEditor, event_type_id: uuid.UUID, payload: EventTypePatch
) -> EventTypeResponse:
    return EventTypeResponse.model_validate(
        service.update_event_type(db, event_type_id, payload, actor)
    )


@router.get("/halls/{hall_id}/history", summary="Read hall configuration history")
def hall_history(
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor,
        Depends(
            require_permissions(Permission.BANQUET_HALLS_READ, Permission.BANQUET_HISTORY_READ)
        ),
    ],
    hall_id: uuid.UUID,
    page: PageQuery,
) -> PageResponse[HistoryResponse]:
    service.get_hall(db, hall_id)
    targets: tuple[str, ...] = (HALL_AUDIT_TARGET,)
    if actor.has_permission(Permission.BANQUET_RATES_READ):
        targets = (HALL_AUDIT_TARGET, RATE_AUDIT_TARGET)
    return service.configuration_history(db, hall_id, targets, page)


@router.get("/event-types/{event_type_id}/history", summary="Read event type configuration history")
def event_type_history(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor,
        Depends(
            require_permissions(
                Permission.BANQUET_EVENT_TYPES_READ, Permission.BANQUET_HISTORY_READ
            )
        ),
    ],
    event_type_id: uuid.UUID,
    page: PageQuery,
) -> PageResponse[HistoryResponse]:
    service.get_event_type(db, event_type_id)
    return service.configuration_history(db, event_type_id, (EVENT_TYPE_AUDIT_TARGET,), page)
