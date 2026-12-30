"""Banquet configuration operations and transactional audit recording."""

import uuid
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import BadRequestError, ConflictError, NotFoundError
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import list_audit_logs, record_audit
from stayeasy.modules.banquet.allocations import reservation_blocks_future
from stayeasy.modules.banquet.models import (
    EVENT_TYPE_AUDIT_TARGET,
    HALL_AUDIT_TARGET,
    RATE_AUDIT_TARGET,
    BanquetHall,
    BanquetHallLayout,
    BanquetHallRate,
    EventType,
)
from stayeasy.modules.banquet.schemas import (
    ConditionUpdate,
    ConfigurationResponse,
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
)
from stayeasy.modules.hotel.models import Floor, Hotel
from stayeasy.modules.hotel.service import get_hotel

_HOTEL_ID = select(Hotel.id).scalar_subquery()
_SNAPSHOT_EXCLUDE = {"created_at", "updated_at", "created_by_id", "updated_by_id"}


def _page[T, R: ConfigurationResponse](
    db: Session, query: Select[T], response: type[R], page: PageParams
) -> PageResponse[R]:
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.scalars(query.limit(page.limit).offset(page.offset))
    return PageResponse(
        items=[response.model_validate(row) for row in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


def _property(db: Session, hotel_id: uuid.UUID | None) -> Hotel:
    hotel = get_hotel(db)
    if hotel_id is not None and hotel.id != hotel_id:
        raise NotFoundError("Hotel property was not found.", code="banquet_property_not_found")
    return hotel


def get_hall(db: Session, hall_id: uuid.UUID, *, lock: bool = False) -> BanquetHall:
    query = select(BanquetHall).where(BanquetHall.id == hall_id, BanquetHall.hotel_id == _HOTEL_ID)
    hall = db.scalar(query.with_for_update() if lock else query)
    if hall is None:
        raise NotFoundError("Banquet hall was not found.", code="banquet_hall_not_found")
    return hall


def _validate_floor(db: Session, hotel_id: uuid.UUID, floor_id: uuid.UUID | None) -> None:
    if (
        floor_id is not None
        and db.scalar(select(Floor.id).where(Floor.id == floor_id, Floor.hotel_id == hotel_id))
        is None
    ):
        raise NotFoundError(
            "Floor was not found for this property.", code="banquet_floor_not_found"
        )


def _snapshot(response: type[ConfigurationResponse], entity: object) -> dict[str, Any]:
    return response.model_validate(entity).model_dump(mode="json", exclude=_SNAPSHOT_EXCLUDE)


def _audit_change(
    db: Session,
    actor: AuthenticatedActor,
    *,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    hotel_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any],
    reason: str | None = None,
) -> None:
    record_audit(
        db,
        actor_id=actor.user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        old_values=before,
        new_values={
            "entity_id": after["id"],
            "hotel_id": hotel_id,
            "reason": reason,
            "configuration": after,
        },
    )


def _apply(entity: object, changes: dict[str, Any]) -> None:
    for field, value in changes.items():
        setattr(entity, field, value)


def _changes(entity: object, requested: dict[str, Any]) -> dict[str, Any]:
    return {field: value for field, value in requested.items() if getattr(entity, field) != value}


def list_halls(db: Session, filters: HallFilters) -> PageResponse[HallResponse]:
    query = select(BanquetHall).where(BanquetHall.hotel_id == _HOTEL_ID)
    for column, value in (
        (BanquetHall.code, filters.code),
        (BanquetHall.floor_id, filters.floor_id),
        (BanquetHall.climate_type, filters.climate_type),
        (BanquetHall.is_active, filters.is_active),
        (BanquetHall.operational_condition, filters.operational_condition),
    ):
        if value is not None:
            query = query.where(column == value)
    if filters.name is not None:
        query = query.where(BanquetHall.name.icontains(filters.name, autoescape=True))
    if filters.location is not None:
        query = query.where(BanquetHall.location.icontains(filters.location, autoescape=True))
    if filters.min_capacity is not None:
        query = query.where(BanquetHall.max_capacity >= filters.min_capacity)
    if filters.charging_basis is not None:
        query = query.where(
            select(BanquetHallRate.id)
            .where(
                BanquetHallRate.hall_id == BanquetHall.id,
                BanquetHallRate.charging_basis == filters.charging_basis,
                BanquetHallRate.is_active,
            )
            .exists()
        )
    return _page(db, query.order_by(BanquetHall.name, BanquetHall.id), HallResponse, filters)


def create_hall(db: Session, payload: HallCreate, actor: AuthenticatedActor) -> BanquetHall:
    with unit_of_work(db):
        hotel = _property(db, payload.hotel_id)
        _validate_floor(db, hotel.id, payload.floor_id)
        hall = BanquetHall(
            **payload.model_dump(
                exclude={"hotel_id"}
                | {
                    name
                    for name in ("operating_open_minute", "operating_duration_minutes")
                    if getattr(payload, name) is None
                }
            ),
            hotel_id=hotel.id,
            created_by_id=actor.user_id,
            updated_by_id=actor.user_id,
        )
        db.add(hall)
        db.flush()
        _audit_change(
            db,
            actor,
            action="banquet.hall.created",
            target_type=HALL_AUDIT_TARGET,
            target_id=hall.id,
            hotel_id=hall.hotel_id,
            before=None,
            after=_snapshot(HallResponse, hall),
        )
    return hall


def _update_hall(
    db: Session,
    hall: BanquetHall,
    actor: AuthenticatedActor,
    *,
    requested: dict[str, Any],
    action: str,
    reason: str,
) -> BanquetHall:
    changes = _changes(hall, requested)
    if changes:
        before = _snapshot(HallResponse, hall)
        _apply(hall, changes)
        hall.updated_by_id = actor.user_id
        db.flush()
        _audit_change(
            db,
            actor,
            action=action,
            target_type=HALL_AUDIT_TARGET,
            target_id=hall.id,
            hotel_id=hall.hotel_id,
            before=before,
            after=_snapshot(HallResponse, hall),
            reason=reason,
        )
    return hall


def update_hall(
    db: Session, hall_id: uuid.UUID, payload: HallPatch, actor: AuthenticatedActor
) -> BanquetHall:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        if "floor_id" in payload.model_fields_set and payload.floor_id != hall.floor_id:
            _validate_floor(db, hall.hotel_id, payload.floor_id)
        if payload.max_capacity is not None and payload.max_capacity < hall.max_capacity:
            exceeds = db.scalar(
                select(
                    select(BanquetHallLayout.id)
                    .where(
                        BanquetHallLayout.hall_id == hall.id,
                        BanquetHallLayout.max_capacity > payload.max_capacity,
                    )
                    .exists()
                )
            )
            if exceeds:
                raise ConflictError(
                    "Reduce layout capacities before reducing the hall capacity.",
                    code="banquet_layout_exceeds_hall_capacity",
                )
            if reservation_blocks_future(db, hall.id, smaller_capacity=payload.max_capacity):
                raise ConflictError(
                    "Hall capacity is required by an existing blocking reservation.",
                    code="banquet_capacity_in_use",
                )
        changes = payload.model_dump(exclude={"reason"}, exclude_unset=True)
        if _changes(hall, changes).keys() & {"operating_open_minute", "operating_duration_minutes"}:
            if reservation_blocks_future(db, hall.id):
                raise ConflictError(
                    "Resolve existing hall reservations before changing operating hours.",
                    code="banquet_operating_hours_in_use",
                )
            changes["operating_hours_since"] = utc_now()
        return _update_hall(
            db,
            hall,
            actor,
            requested=changes,
            action="banquet.hall.updated",
            reason=payload.reason,
        )


def set_hall_activation(
    db: Session, hall_id: uuid.UUID, actor: AuthenticatedActor, *, active: bool, reason: str
) -> BanquetHall:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        if hall.is_active and not active and reservation_blocks_future(db, hall.id):
            raise ConflictError(
                "A blocking reservation still requires this hall.", code="banquet_hall_in_use"
            )
        return _update_hall(
            db,
            hall,
            actor,
            requested={"is_active": active},
            action="banquet.hall.activated" if active else "banquet.hall.deactivated",
            reason=reason,
        )


def set_hall_condition(
    db: Session, hall_id: uuid.UUID, payload: ConditionUpdate, actor: AuthenticatedActor
) -> BanquetHall:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        return _update_hall(
            db,
            hall,
            actor,
            requested={"operational_condition": payload.operational_condition},
            action="banquet.hall.condition_changed",
            reason=payload.reason,
        )


def _validate_layout_capacity(hall: BanquetHall, capacity: int) -> None:
    if capacity > hall.max_capacity:
        raise BadRequestError(
            "Layout capacity cannot exceed the hall capacity.",
            code="banquet_layout_exceeds_hall_capacity",
        )


def list_layouts(db: Session, hall_id: uuid.UUID, page: PageParams) -> PageResponse[LayoutResponse]:
    hall = get_hall(db, hall_id)
    query = (
        select(BanquetHallLayout)
        .where(BanquetHallLayout.hall_id == hall.id)
        .order_by(BanquetHallLayout.name, BanquetHallLayout.id)
    )
    return _page(db, query, LayoutResponse, page)


def create_layout(
    db: Session, hall_id: uuid.UUID, payload: LayoutCreate, actor: AuthenticatedActor
) -> BanquetHallLayout:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        _validate_layout_capacity(hall, payload.max_capacity)
        layout = BanquetHallLayout(
            hall_id=hall.id,
            hall_capacity=hall.max_capacity,
            name=payload.name,
            max_capacity=payload.max_capacity,
            created_by_id=actor.user_id,
            updated_by_id=actor.user_id,
        )
        db.add(layout)
        db.flush()
        _audit_change(
            db,
            actor,
            action="banquet.layout.created",
            target_type=HALL_AUDIT_TARGET,
            target_id=hall.id,
            hotel_id=hall.hotel_id,
            before=None,
            after=_snapshot(LayoutResponse, layout),
        )
    return layout


def update_layout(
    db: Session,
    hall_id: uuid.UUID,
    layout_id: uuid.UUID,
    payload: LayoutPatch,
    actor: AuthenticatedActor,
) -> BanquetHallLayout:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        layout = db.scalar(
            select(BanquetHallLayout).where(
                BanquetHallLayout.id == layout_id, BanquetHallLayout.hall_id == hall.id
            )
        )
        if layout is None:
            raise NotFoundError("Banquet layout was not found.", code="banquet_layout_not_found")
        if payload.max_capacity is not None:
            _validate_layout_capacity(hall, payload.max_capacity)
            if payload.max_capacity < layout.max_capacity and reservation_blocks_future(
                db, hall.id, smaller_capacity=payload.max_capacity, layout_id=layout.id
            ):
                raise ConflictError(
                    "Layout capacity is required by an existing blocking reservation.",
                    code="banquet_capacity_in_use",
                )
        changes = _changes(layout, payload.model_dump(exclude={"reason"}, exclude_unset=True))
        if changes:
            before = _snapshot(LayoutResponse, layout)
            _apply(layout, changes)
            layout.updated_by_id = actor.user_id
            db.flush()
            _audit_change(
                db,
                actor,
                action="banquet.layout.updated",
                target_type=HALL_AUDIT_TARGET,
                target_id=hall.id,
                hotel_id=hall.hotel_id,
                before=before,
                after=_snapshot(LayoutResponse, layout),
                reason=payload.reason,
            )
    return layout


def _validate_currency(db: Session, hall: BanquetHall, currency: str | None) -> str:
    current = db.scalar(select(Hotel.currency_code).where(Hotel.id == hall.hotel_id))
    if current is None:
        raise NotFoundError("Hotel property was not found.", code="banquet_property_not_found")
    if currency is not None and currency != current:
        raise BadRequestError(
            "Rate currency must match the property currency.", code="banquet_currency_mismatch"
        )
    return current


def list_rates(db: Session, hall_id: uuid.UUID, filters: RateFilters) -> PageResponse[RateResponse]:
    hall = get_hall(db, hall_id)
    query = select(BanquetHallRate).where(BanquetHallRate.hall_id == hall.id)
    if filters.is_active is not None:
        query = query.where(BanquetHallRate.is_active == filters.is_active)
    if filters.charging_basis is not None:
        query = query.where(BanquetHallRate.charging_basis == filters.charging_basis)
    return _page(
        db,
        query.order_by(
            BanquetHallRate.charging_basis,
            BanquetHallRate.effective_from.desc(),
            BanquetHallRate.id,
        ),
        RateResponse,
        filters,
    )


def create_rate(
    db: Session, hall_id: uuid.UUID, payload: RateCreate, actor: AuthenticatedActor
) -> BanquetHallRate:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        currency = _validate_currency(db, hall, payload.currency_code)
        rate = BanquetHallRate(
            hall_id=hall.id,
            hotel_id=hall.hotel_id,
            charging_basis=payload.charging_basis,
            amount=payload.amount,
            currency_code=currency,
            is_active=payload.is_active,
            created_by_id=actor.user_id,
            updated_by_id=actor.user_id,
        )
        db.add(rate)
        db.flush()
        _audit_change(
            db,
            actor,
            action="banquet.rate.created",
            target_type=RATE_AUDIT_TARGET,
            target_id=hall.id,
            hotel_id=hall.hotel_id,
            before=None,
            after=_snapshot(RateResponse, rate),
        )
    return rate


def update_rate(
    db: Session,
    hall_id: uuid.UUID,
    rate_id: uuid.UUID,
    payload: RatePatch,
    actor: AuthenticatedActor,
) -> BanquetHallRate:
    with unit_of_work(db):
        hall = get_hall(db, hall_id, lock=True)
        rate = db.scalar(
            select(BanquetHallRate).where(
                BanquetHallRate.id == rate_id, BanquetHallRate.hall_id == hall.id
            )
        )
        if rate is None:
            raise NotFoundError("Banquet rate was not found.", code="banquet_rate_not_found")
        if (
            payload.currency_code is not None
            and payload.currency_code != rate.currency_code
            and payload.amount is None
        ):
            raise BadRequestError(
                "Provide an amount when changing the rate currency.",
                code="banquet_currency_requires_amount",
            )
        will_be_active = rate.is_active if payload.is_active is None else payload.is_active
        if will_be_active or payload.currency_code is not None:
            _validate_currency(db, hall, payload.currency_code or rate.currency_code)
        changes = _changes(rate, payload.model_dump(exclude={"reason"}, exclude_unset=True))
        if changes:
            before = _snapshot(RateResponse, rate)
            _apply(rate, changes)
            rate.effective_from = utc_now()
            rate.updated_by_id = actor.user_id
            db.flush()
            _audit_change(
                db,
                actor,
                action="banquet.rate.updated",
                target_type=RATE_AUDIT_TARGET,
                target_id=hall.id,
                hotel_id=hall.hotel_id,
                before=before,
                after=_snapshot(RateResponse, rate),
                reason=payload.reason,
            )
    return rate


def get_event_type(db: Session, event_type_id: uuid.UUID, *, lock: bool = False) -> EventType:
    query = select(EventType).where(EventType.id == event_type_id, EventType.hotel_id == _HOTEL_ID)
    event_type = db.scalar(query.with_for_update() if lock else query)
    if event_type is None:
        raise NotFoundError(
            "Banquet event type was not found.", code="banquet_event_type_not_found"
        )
    return event_type


def list_event_types(db: Session, filters: EventTypeFilters) -> PageResponse[EventTypeResponse]:
    query = select(EventType).where(EventType.hotel_id == _HOTEL_ID)
    if filters.name is not None:
        query = query.where(EventType.name.icontains(filters.name, autoescape=True))
    if filters.code is not None:
        query = query.where(EventType.code == filters.code)
    if filters.is_active is not None:
        query = query.where(EventType.is_active == filters.is_active)
    return _page(db, query.order_by(EventType.name, EventType.id), EventTypeResponse, filters)


def create_event_type(
    db: Session, payload: EventTypeCreate, actor: AuthenticatedActor
) -> EventType:
    with unit_of_work(db):
        hotel = _property(db, payload.hotel_id)
        event_type = EventType(
            **payload.model_dump(exclude={"hotel_id"}),
            hotel_id=hotel.id,
            created_by_id=actor.user_id,
            updated_by_id=actor.user_id,
        )
        db.add(event_type)
        db.flush()
        _audit_change(
            db,
            actor,
            action="banquet.event_type.created",
            target_type=EVENT_TYPE_AUDIT_TARGET,
            target_id=event_type.id,
            hotel_id=event_type.hotel_id,
            before=None,
            after=_snapshot(EventTypeResponse, event_type),
        )
    return event_type


def update_event_type(
    db: Session, event_type_id: uuid.UUID, payload: EventTypePatch, actor: AuthenticatedActor
) -> EventType:
    with unit_of_work(db):
        event_type = get_event_type(db, event_type_id, lock=True)
        changes = _changes(event_type, payload.model_dump(exclude={"reason"}, exclude_unset=True))
        if changes:
            before = _snapshot(EventTypeResponse, event_type)
            _apply(event_type, changes)
            event_type.updated_by_id = actor.user_id
            db.flush()
            _audit_change(
                db,
                actor,
                action="banquet.event_type.updated",
                target_type=EVENT_TYPE_AUDIT_TARGET,
                target_id=event_type.id,
                hotel_id=event_type.hotel_id,
                before=before,
                after=_snapshot(EventTypeResponse, event_type),
                reason=payload.reason,
            )
    return event_type


def configuration_history(
    db: Session, target_id: uuid.UUID, target_types: tuple[str, ...], page: PageParams
) -> PageResponse[HistoryResponse]:
    entries, total = list_audit_logs(
        db,
        target_id=str(target_id),
        target_types=target_types,
        limit=page.limit,
        offset=page.offset,
    )
    items: list[HistoryResponse] = []
    for entry in entries:
        payload = entry.new_values or {}
        items.append(
            HistoryResponse(
                id=entry.id,
                entity_id=uuid.UUID(payload["entity_id"]),
                hotel_id=uuid.UUID(payload["hotel_id"]),
                actor_id=entry.actor_id,
                action=entry.action,
                old_values=entry.old_values,
                new_values=payload["configuration"],
                reason=payload["reason"],
                correlation_id=entry.correlation_id,
                occurred_at=entry.occurred_at,
            )
        )
    return PageResponse(items=items, total=total, limit=page.limit, offset=page.offset)
