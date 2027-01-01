"""Database-side availability and paged scheduling reads."""

import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.core.time import utc_now
from stayeasy.modules.audit.service import list_audit_logs
from stayeasy.modules.banquet.allocation_models import AllocationCategory, BanquetAllocation
from stayeasy.modules.banquet.allocation_schemas import (
    AllocationHistoryEntry,
    AllocationQuery,
    AllocationSummary,
    AvailabilityQuery,
    AvailabilityResponse,
    AvailableHall,
    Eligibility,
    MaintenanceResponse,
)
from stayeasy.modules.banquet.allocations import (
    allocation_summary,
    audit_target,
    maintenance_response,
)
from stayeasy.modules.banquet.models import BanquetHall, BanquetHallLayout, HallCondition
from stayeasy.modules.banquet.occupancy import physical_overlap
from stayeasy.modules.banquet.operating_hours import hall_open_for_window
from stayeasy.modules.banquet.scheduling import build_schedule
from stayeasy.modules.banquet.service import get_hall
from stayeasy.modules.hotel.service import get_hotel


def search_availability(db: Session, filters: AvailabilityQuery) -> AvailabilityResponse:
    hotel = get_hotel(db)
    window = build_schedule(
        filters.start_at, filters.end_at, filters.setup_minutes, filters.cleanup_minutes
    )
    overlaps = (
        select(BanquetAllocation.id)
        .where(
            BanquetAllocation.hall_id == BanquetHall.id,
            BanquetAllocation.released_at.is_(None),
            BanquetAllocation.effective_range.overlaps(window.effective_range),
        )
        .exists()
    )
    query = (
        select(
            BanquetHall.id,
            BanquetHall.name,
            BanquetHall.code,
            BanquetHall.location,
            BanquetHall.max_capacity,
            BanquetHall.climate_type,
            BanquetHall.operational_condition,
            BanquetHallLayout.id.label("layout_id"),
            BanquetHallLayout.name.label("layout_name"),
            BanquetHallLayout.max_capacity.label("layout_capacity"),
        )
        .outerjoin(
            BanquetHallLayout,
            (BanquetHallLayout.hall_id == BanquetHall.id)
            & (func.lower(BanquetHallLayout.name) == func.lower(filters.layout_name)),
        )
        .where(
            BanquetHall.hotel_id == hotel.id,
            BanquetHall.is_active.is_(True),
            hall_open_for_window(window, hotel.timezone),
            ~overlaps,
            ~physical_overlap(BanquetHall.id, window, utc_now()),
        )
    )
    if filters.hall_id is not None:
        query = query.where(BanquetHall.id == filters.hall_id)
    if filters.location is not None:
        query = query.where(BanquetHall.location.icontains(filters.location, autoescape=True))
    if filters.climate_type is not None:
        query = query.where(BanquetHall.climate_type == filters.climate_type)
    if not filters.include_uncertain:
        query = query.where(BanquetHall.operational_condition == HallCondition.READY)
    if filters.layout_name is not None:
        query = query.where(BanquetHallLayout.id.is_not(None))
    if filters.guest_count is not None:
        query = query.where(BanquetHall.max_capacity >= filters.guest_count)
        if filters.layout_name is not None:
            query = query.where(BanquetHallLayout.max_capacity >= filters.guest_count)

    # The total and the page share one PostgreSQL statement snapshot, even for empty pages.
    candidates = query.cte()
    page = (
        select(candidates)
        .order_by(candidates.c.name, candidates.c.id)
        .limit(filters.limit)
        .offset(filters.offset)
        .subquery()
    )
    count = select(func.count().label("total")).select_from(candidates).subquery()
    rows = (
        db.execute(
            select(page, count.c.total)
            .select_from(count.outerjoin(page, true()))
            .order_by(page.c.name, page.c.id)
        )
        .mappings()
        .all()
    )
    items = [
        AvailableHall.model_validate(
            dict(row)
            | {
                "eligibility": Eligibility.AVAILABLE
                if row["operational_condition"] == HallCondition.READY
                else Eligibility.MAINTENANCE_END_UNKNOWN,
            }
        )
        for row in rows
        if row["id"] is not None
    ]
    timezone = ZoneInfo(hotel.timezone)
    return AvailabilityResponse(
        items=items,
        total=rows[0]["total"],
        limit=filters.limit,
        offset=filters.offset,
        hotel_timezone=hotel.timezone,
        effective_start=window.effective_start.astimezone(timezone),
        effective_end=window.effective_end.astimezone(timezone),
    )


def _allocation_page(
    db: Session,
    hall_id: uuid.UUID,
    filters: AllocationQuery,
    *,
    maintenance_only: bool,
) -> tuple[list[BanquetAllocation], int]:
    hall = get_hall(db, hall_id)
    window = build_schedule(filters.start_at, filters.end_at)
    query = select(BanquetAllocation).where(
        BanquetAllocation.hall_id == hall.id,
        BanquetAllocation.effective_range.overlaps(window.effective_range),
    )
    if not filters.include_released:
        query = query.where(BanquetAllocation.released_at.is_(None))
    if maintenance_only:
        query = query.where(BanquetAllocation.category == AllocationCategory.MAINTENANCE)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    allocations = db.scalars(
        query.order_by(func.lower(BanquetAllocation.effective_range), BanquetAllocation.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(allocations), total


def list_allocations(
    db: Session, hall_id: uuid.UUID, filters: AllocationQuery
) -> PageResponse[AllocationSummary]:
    rows, total = _allocation_page(db, hall_id, filters, maintenance_only=False)
    return PageResponse(
        items=[allocation_summary(row) for row in rows],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


def list_maintenance(
    db: Session, hall_id: uuid.UUID, filters: AllocationQuery
) -> PageResponse[MaintenanceResponse]:
    rows, total = _allocation_page(db, hall_id, filters, maintenance_only=True)
    return PageResponse(
        items=[maintenance_response(row) for row in rows],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


def allocation_history(
    db: Session, allocation: BanquetAllocation, page: PageParams
) -> PageResponse[AllocationHistoryEntry]:
    logs, total = list_audit_logs(
        db,
        target_type=audit_target(allocation.category),
        target_id=str(allocation.id),
        limit=page.limit,
        offset=page.offset,
    )
    items = []
    for log in logs:
        payload = log.new_values or {}
        items.append(
            AllocationHistoryEntry(
                id=log.id,
                actor_id=log.actor_id,
                action=log.action,
                occurred_at=log.occurred_at,
                correlation_id=log.correlation_id,
                reason=payload.get("reason"),
                old_values=log.old_values,
                new_values=payload["allocation"],
            )
        )
    return PageResponse(items=items, total=total, limit=page.limit, offset=page.offset)
