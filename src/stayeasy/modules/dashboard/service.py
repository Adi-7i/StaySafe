"""Read-only dashboard aggregation, floor overview, and unified search queries."""

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    BookingStatus,
    OperationalState,
    PaymentType,
    StayAssignmentStatus,
    StayStatus,
)
from stayeasy.core.exceptions import BadRequestError, ForbiddenError
from stayeasy.core.money import ZERO_MONEY, quantize_money
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.availability.service import get_availability_summary
from stayeasy.modules.bookings.models import Booking, RoomAllocation, Stay, StayRoomAssignment
from stayeasy.modules.dashboard.schemas import (
    DashboardAvailabilityPayload,
    DashboardFinancialSummary,
    DashboardFloorsResponse,
    DashboardFloorSummary,
    DashboardOccupancyResponse,
    DashboardOverviewResponse,
    DashboardRoomCard,
    GlobalSearchRequest,
    GlobalSearchResponse,
    GlobalSearchResultItem,
    ReservationStaySearchItem,
    ReservationStaySearchRequest,
    ReservationStaySearchResponse,
)
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.guests.rules import normalize_name_query
from stayeasy.modules.hotel.models import Floor, Hotel, Room
from stayeasy.modules.payments.models import Payment
from stayeasy.modules.stays.service import get_operations_occupancy


def resolve_hotel_context(db: Session, settings: Settings) -> tuple[str, str]:
    """Return authoritative (timezone, currency_code) from hotels with settings fallback."""
    row = db.execute(select(Hotel.timezone, Hotel.currency_code).limit(1)).first()
    if row is None:
        return settings.hotel_timezone, settings.default_currency
    return str(row[0]), str(row[1])


def hotel_day_bounds_utc(target_date: date, tz_name: str) -> tuple[datetime, datetime]:
    """Convert hotel-local business date to half-open UTC datetime bounds ``[start, end)``."""
    tz = ZoneInfo(tz_name)
    start_local = datetime.combine(target_date, time.min, tzinfo=tz)
    end_local = datetime.combine(target_date + timedelta(days=1), time.min, tzinfo=tz)
    return start_local.astimezone(ZoneInfo("UTC")), end_local.astimezone(ZoneInfo("UTC"))


def safe_percent(numerator: int, denominator: int) -> Decimal:
    if denominator <= 0:
        return ZERO_MONEY
    return quantize_money((Decimal(numerator) / Decimal(denominator)) * Decimal("100"))


def get_dashboard_overview(
    db: Session,
    *,
    settings: Settings,
    actor: AuthenticatedActor,
    target_date: date | None = None,
    include_financial: bool = True,
) -> DashboardOverviewResponse:
    """Build authoritative reception dashboard snapshot with gated financial metrics."""
    now = utc_now()
    tz_name, currency_code = resolve_hotel_context(db, settings)
    day = target_date or to_hotel_date(now, tz_name)
    tomorrow = day + timedelta(days=1)
    start_utc, end_utc = hotel_day_bounds_utc(day, tz_name)

    rooms = list(db.scalars(select(Room)).all())
    active_rooms = [r for r in rooms if r.is_active]
    inactive_count = len(rooms) - len(active_rooms)
    active_ids = {r.id for r in active_rooms}

    occupied_ids = set(
        db.scalars(
            select(StayRoomAssignment.room_id).where(
                StayRoomAssignment.status == StayAssignmentStatus.ACTIVE
            )
        ).all()
    )
    allocated_today_ids = set(
        db.scalars(
            select(RoomAllocation.room_id).where(
                RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
                RoomAllocation.start_date < tomorrow,
                RoomAllocation.end_date > day,
            )
        ).all()
    )
    reserved_not_occ = len((allocated_today_ids & active_ids) - occupied_ids)
    assigned_ids = occupied_ids | allocated_today_ids
    unassigned_rooms = [room for room in active_rooms if room.id not in assigned_ids]
    cleaning_count = sum(
        1 for r in unassigned_rooms if r.operational_state == OperationalState.CLEANING
    )
    maintenance_count = sum(
        1 for r in unassigned_rooms if r.operational_state == OperationalState.MAINTENANCE
    )
    available_today = sum(
        1 for r in unassigned_rooms if r.operational_state == OperationalState.READY
    )

    expected_arrivals = (
        db.scalar(
            select(func.count(Booking.id)).where(
                Booking.check_in_date == day,
                Booking.status.in_((BookingStatus.PENDING, BookingStatus.CONFIRMED)),
            )
        )
        or 0
    )
    completed_check_ins = (
        db.scalar(
            select(func.count(Stay.id)).where(
                Stay.actual_check_in_at >= start_utc,
                Stay.actual_check_in_at < end_utc,
            )
        )
        or 0
    )
    expected_departures = (
        db.scalar(
            select(func.count(Stay.id))
            .join(Booking, Stay.booking_id == Booking.id)
            .where(Stay.status == StayStatus.ACTIVE, Booking.check_out_date == day)
        )
        or 0
    )
    completed_check_outs = (
        db.scalar(
            select(func.count(Stay.id)).where(
                Stay.status == StayStatus.COMPLETED,
                Stay.actual_check_out_at.is_not(None),
                Stay.actual_check_out_at >= start_utc,
                Stay.actual_check_out_at < end_utc,
            )
        )
        or 0
    )
    in_house_guests = (
        db.scalar(
            select(func.coalesce(func.sum(Booking.guest_count), 0))
            .join(Stay, Stay.booking_id == Booking.id)
            .where(Stay.status == StayStatus.ACTIVE)
        )
        or 0
    )
    overdue_departures = (
        db.scalar(
            select(func.count(Stay.id))
            .join(Booking, Stay.booking_id == Booking.id)
            .where(Stay.status == StayStatus.ACTIVE, Booking.check_out_date < day)
        )
        or 0
    )

    fin_summary: DashboardFinancialSummary | None = None
    if include_financial and actor.has_permission(Permission.DASHBOARD_FINANCIAL_READ):
        pay_rows = db.execute(
            select(Payment.payment_type, func.coalesce(func.sum(Payment.amount), 0), func.count())
            .where(
                Payment.occurred_at >= start_utc,
                Payment.occurred_at < end_utc,
                Payment.currency_code == currency_code,
            )
            .group_by(Payment.payment_type)
        ).all()
        gross = ZERO_MONEY
        refunds = ZERO_MONEY
        reversals = ZERO_MONEY
        tx_count = 0
        for p_type, amt_sum, cnt in pay_rows:
            tx_count += int(cnt)
            amt = quantize_money(Decimal(str(amt_sum)))
            if p_type == PaymentType.PAYMENT:
                gross += amt
            elif p_type == PaymentType.REFUND:
                refunds += amt
            elif p_type == PaymentType.REVERSAL:
                reversals += amt
        fin_summary = DashboardFinancialSummary(
            currency_code=currency_code,
            gross_receipts_today=quantize_money(gross),
            completed_refunds_today=quantize_money(refunds),
            payment_reversals_today=quantize_money(reversals),
            net_collections_today=quantize_money(gross - refunds - reversals),
            transactions_count_today=tx_count,
        )

    occ_num = len(occupied_ids & active_ids)
    occ_den = len(active_rooms)
    return DashboardOverviewResponse(
        as_of=now,
        hotel_date=day,
        hotel_timezone=tz_name,
        total_rooms=len(rooms),
        active_rooms=len(active_rooms),
        inactive_rooms=inactive_count,
        occupied_rooms=occ_num,
        reserved_not_occupied_rooms=reserved_not_occ,
        available_today_rooms=available_today,
        cleaning_rooms=cleaning_count,
        maintenance_rooms=maintenance_count,
        expected_arrivals_today=int(expected_arrivals),
        completed_check_ins_today=int(completed_check_ins),
        expected_departures_today=int(expected_departures),
        completed_check_outs_today=int(completed_check_outs),
        in_house_guests_count=int(in_house_guests),
        overdue_departures_count=int(overdue_departures),
        physical_occupancy_numerator=occ_num,
        physical_occupancy_denominator=occ_den,
        physical_occupancy_percent=safe_percent(occ_num, occ_den),
        financial_summary=fin_summary,
    )


def get_dashboard_floors(
    db: Session,
    *,
    settings: Settings,
    floor_id: uuid.UUID | None = None,
    room_type_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    operational_state: OperationalState | None = None,
    is_occupied: bool | None = None,
    check_in_date: date | None = None,
    check_out_date: date | None = None,
) -> DashboardFloorsResponse:
    """Efficient batched floor-wise room dashboard (no N+1 per-room queries)."""
    if (check_in_date is None) != (check_out_date is None):
        raise BadRequestError(
            "Provide both check_in_date and check_out_date when filtering by interval.",
            code="invalid_date_range",
        )
    if check_in_date and check_out_date and check_out_date <= check_in_date:
        raise BadRequestError(
            "check_out_date must be strictly after check_in_date.",
            code="invalid_date_range",
        )

    now = utc_now()
    tz_name, _ = resolve_hotel_context(db, settings)
    day = to_hotel_date(now, tz_name)
    win_start = check_in_date or day
    win_end = check_out_date or (day + timedelta(days=1))

    floor_stmt = select(Floor).order_by(Floor.display_order.asc(), Floor.floor_number.asc())
    if floor_id is not None:
        floor_stmt = floor_stmt.where(Floor.id == floor_id)
    floors = list(db.scalars(floor_stmt).all())

    room_stmt = select(Room).options(selectinload(Room.room_type)).order_by(Room.room_number.asc())
    if floor_id is not None:
        room_stmt = room_stmt.where(Room.floor_id == floor_id)
    if room_type_id is not None:
        room_stmt = room_stmt.where(Room.room_type_id == room_type_id)
    if is_active is not None:
        room_stmt = room_stmt.where(Room.is_active.is_(is_active))
    if operational_state is not None:
        room_stmt = room_stmt.where(Room.operational_state == operational_state)
    rooms = list(db.scalars(room_stmt).all())

    active_assignments = list(
        db.scalars(
            select(StayRoomAssignment)
            .options(selectinload(StayRoomAssignment.stay).selectinload(Stay.booking))
            .where(StayRoomAssignment.status == StayAssignmentStatus.ACTIVE)
        ).all()
    )
    occ_by_room = {a.room_id: a for a in active_assignments}
    guest_ids = {a.stay.booking.primary_guest_id for a in active_assignments}
    guest_names: dict[uuid.UUID, str] = {}
    if guest_ids:
        rows = db.execute(select(Guest.id, Guest.full_name).where(Guest.id.in_(guest_ids))).all()
        guest_names = {r[0]: str(r[1]) for r in rows}

    allocs = list(
        db.scalars(
            select(RoomAllocation)
            .options(selectinload(RoomAllocation.booking))
            .where(
                RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
                RoomAllocation.start_date < win_end,
                RoomAllocation.end_date > win_start,
            )
        ).all()
    )
    alloc_by_room = {a.room_id: a for a in allocs}

    cards_by_floor: dict[uuid.UUID, list[DashboardRoomCard]] = defaultdict(list)
    for room in rooms:
        assign = occ_by_room.get(room.id)
        room_occ = assign is not None
        if is_occupied is not None and room_occ != is_occupied:
            continue
        alloc = alloc_by_room.get(room.id)
        booking_ref: str | None = None
        guest_name: str | None = None
        active_stay_id: uuid.UUID | None = None
        planned_out: date | None = None
        overdue = False
        if assign is not None:
            b = assign.stay.booking
            active_stay_id = assign.stay_id
            booking_ref = b.booking_reference
            guest_name = guest_names.get(b.primary_guest_id)
            planned_out = b.check_out_date
            overdue = planned_out < day
        elif alloc is not None:
            booking_ref = alloc.booking.booking_reference

        cards_by_floor[room.floor_id].append(
            DashboardRoomCard(
                room_id=room.id,
                room_number=room.room_number,
                room_type_id=room.room_type_id,
                room_type_code=room.room_type.code,
                room_type_name=room.room_type.name,
                effective_capacity=room.effective_capacity,
                is_active=room.is_active,
                operational_state=room.operational_state,
                is_occupied=room_occ,
                is_immediately_eligible=(
                    room.is_active
                    and room.operational_state == OperationalState.READY
                    and not room_occ
                ),
                has_reservation_in_window=alloc is not None,
                allocation_status=alloc.status if alloc is not None else None,
                active_stay_id=active_stay_id,
                booking_reference=booking_ref,
                current_guest_name=guest_name,
                planned_check_out_date=planned_out,
                is_overdue=overdue,
            )
        )

    floor_items = [
        DashboardFloorSummary(
            floor_id=fl.id,
            floor_number=fl.floor_number,
            name=fl.name,
            display_order=fl.display_order,
            is_active=fl.is_active,
            total_rooms=len(cards),
            active_rooms=sum(1 for c in cards if c.is_active),
            occupied_rooms=sum(1 for c in cards if c.is_occupied),
            cleaning_rooms=sum(
                1 for c in cards if c.is_active and c.operational_state == OperationalState.CLEANING
            ),
            maintenance_rooms=sum(
                1
                for c in cards
                if c.is_active and c.operational_state == OperationalState.MAINTENANCE
            ),
            ready_unoccupied_rooms=sum(1 for c in cards if c.is_immediately_eligible),
            rooms=cards,
        )
        for fl in floors
        for cards in (cards_by_floor[fl.id],)
    ]
    return DashboardFloorsResponse(
        as_of=now,
        hotel_date=day,
        hotel_timezone=tz_name,
        floors=floor_items,
    )


def get_dashboard_availability(
    db: Session,
    *,
    settings: Settings,
    check_in_date: date | None = None,
    check_out_date: date | None = None,
) -> DashboardAvailabilityPayload:
    tz_name, _ = resolve_hotel_context(db, settings)
    today = to_hotel_date(utc_now(), tz_name)
    ci = check_in_date or today
    co = check_out_date or (ci + timedelta(days=1))
    return get_availability_summary(db, check_in_date=ci, check_out_date=co)


def get_dashboard_occupancy(
    db: Session,
    *,
    settings: Settings,
    target_date: date | None = None,
) -> DashboardOccupancyResponse:
    snapshot = get_operations_occupancy(db, settings=settings, target_date=target_date)
    ready_den = snapshot.ready_unoccupied_rooms + snapshot.occupied_rooms
    return DashboardOccupancyResponse(
        snapshot=snapshot,
        physical_occupancy_numerator=snapshot.occupied_rooms,
        active_inventory_denominator=snapshot.active_rooms,
        physical_occupancy_percent_of_active=safe_percent(
            snapshot.occupied_rooms, snapshot.active_rooms
        ),
        ready_inventory_denominator=ready_den,
        physical_occupancy_percent_of_ready=safe_percent(snapshot.occupied_rooms, ready_den),
    )


def global_search(
    db: Session,
    *,
    payload: GlobalSearchRequest,
    actor: AuthenticatedActor,
) -> GlobalSearchResponse:
    """Permission-gated bounded search across guests, reservations, stays, and rooms."""
    q = payload.query.strip()
    pattern = f"%{q}%"
    lim = payload.limit_per_entity

    perm_map = {
        "guests": Permission.SEARCH_GUESTS,
        "reservations": Permission.SEARCH_RESERVATIONS,
        "stays": Permission.SEARCH_STAYS,
        "rooms": Permission.ROOMS_READ,
    }
    permitted = [e for e in payload.entities if actor.has_permission(perm_map[e])]
    if not permitted:
        raise ForbiddenError(
            "You do not have permission to search any of the requested entities.",
            code="insufficient_permissions",
        )

    items: list[GlobalSearchResultItem] = []

    if "guests" in permitted:
        norm_q = normalize_name_query(q)
        g_stmt = select(Guest.id, Guest.full_name, Guest.phone, Guest.is_archived).where(
            or_(
                Guest.normalized_name.ilike(f"%{norm_q}%"),
                Guest.phone_normalized.ilike(pattern),
                Guest.email.ilike(pattern),
            )
        )
        if not payload.include_archived_guests:
            g_stmt = g_stmt.where(Guest.is_archived.is_(False))
        for g_id, g_name, g_phone, g_arch in db.execute(
            g_stmt.order_by(Guest.full_name.asc()).limit(lim)
        ).all():
            items.append(
                GlobalSearchResultItem(
                    entity_type="guest",
                    entity_id=g_id,
                    title=str(g_name),
                    subtitle=str(g_phone) if g_phone else "No phone",
                    status="archived" if g_arch else "active",
                )
            )

    if "reservations" in permitted:
        b_rows = db.execute(
            select(
                Booking.id,
                Booking.booking_reference,
                Booking.status,
                Booking.check_in_date,
                Booking.check_out_date,
                Guest.full_name,
            )
            .join(Guest, Booking.primary_guest_id == Guest.id)
            .where(
                or_(
                    Booking.booking_reference.ilike(pattern),
                    Guest.normalized_name.ilike(f"%{normalize_name_query(q)}%"),
                )
            )
            .order_by(
                (func.upper(Booking.booking_reference) == q.upper()).desc(),
                Booking.created_at.desc(),
            )
            .limit(lim)
        ).all()
        for b_id, b_ref, b_status, ci, co, g_name in b_rows:
            items.append(
                GlobalSearchResultItem(
                    entity_type="reservation",
                    entity_id=b_id,
                    title=str(b_ref),
                    subtitle=f"{g_name} ({ci} -> {co})",
                    status=b_status.value,
                )
            )

    if "stays" in permitted:
        s_rows = db.execute(
            select(
                Stay.id,
                Stay.status,
                Booking.booking_reference,
                Guest.full_name,
            )
            .join(Booking, Stay.booking_id == Booking.id)
            .join(Guest, Booking.primary_guest_id == Guest.id)
            .where(
                or_(
                    Booking.booking_reference.ilike(pattern),
                    Guest.normalized_name.ilike(f"%{normalize_name_query(q)}%"),
                )
            )
            .order_by(Stay.actual_check_in_at.desc())
            .limit(lim)
        ).all()
        for s_id, s_status, b_ref, g_name in s_rows:
            items.append(
                GlobalSearchResultItem(
                    entity_type="stay",
                    entity_id=s_id,
                    title=f"Stay {b_ref}",
                    subtitle=str(g_name),
                    status=s_status.value,
                )
            )

    if "rooms" in permitted:
        r_rows = db.execute(
            select(Room.id, Room.room_number, Room.operational_state, Room.is_active)
            .where(Room.room_number.ilike(pattern))
            .order_by(Room.room_number.asc())
            .limit(lim)
        ).all()
        for r_id, r_num, r_state, r_active in r_rows:
            items.append(
                GlobalSearchResultItem(
                    entity_type="room",
                    entity_id=r_id,
                    title=f"Room {r_num}",
                    subtitle="active" if r_active else "inactive",
                    status=r_state.value,
                )
            )

    return GlobalSearchResponse(permitted_entities=permitted, items=items)


def search_reservations_and_stays(
    db: Session,
    *,
    payload: ReservationStaySearchRequest,
) -> ReservationStaySearchResponse:
    """Centralized multi-filter reservation/stay search without join duplicates."""
    preds: list[ColumnElement[bool]] = []
    if payload.booking_reference and payload.booking_reference.strip():
        preds.append(Booking.booking_reference.ilike(f"%{payload.booking_reference.strip()}%"))
    if payload.reservation_id is not None:
        preds.append(Booking.id == payload.reservation_id)
    if payload.stay_id is not None:
        preds.append(Stay.id == payload.stay_id)
    if payload.guest_name and payload.guest_name.strip():
        norm = normalize_name_query(payload.guest_name)
        preds.append(Guest.normalized_name.ilike(f"%{norm}%"))
    if payload.room_number and payload.room_number.strip():
        room_sub = (
            select(RoomAllocation.id)
            .join(Room, RoomAllocation.room_id == Room.id)
            .where(
                RoomAllocation.booking_id == Booking.id,
                Room.room_number.ilike(f"%{payload.room_number.strip()}%"),
            )
            .exists()
        )
        preds.append(room_sub)
    if payload.source is not None:
        preds.append(Booking.source == payload.source)
    if payload.booking_status is not None:
        preds.append(Booking.status == payload.booking_status)
    if payload.stay_status is not None:
        preds.append(Stay.status == payload.stay_status)
    if payload.arrival_from is not None:
        preds.append(Booking.check_in_date >= payload.arrival_from)
    if payload.arrival_to is not None:
        preds.append(Booking.check_in_date <= payload.arrival_to)
    if payload.departure_from is not None:
        preds.append(Booking.check_out_date >= payload.departure_from)
    if payload.departure_to is not None:
        preds.append(Booking.check_out_date <= payload.departure_to)

    base = (
        select(
            Booking.id,
            Booking.booking_reference,
            Booking.status,
            Booking.source,
            Stay.id,
            Stay.status,
            Guest.id,
            Guest.full_name,
            Booking.check_in_date,
            Booking.check_out_date,
            Booking.guest_count,
            Booking.created_at,
        )
        .join(Guest, Booking.primary_guest_id == Guest.id)
        .outerjoin(Stay, Stay.booking_id == Booking.id)
    )
    count_stmt = (
        select(func.count(func.distinct(Booking.id)))
        .join(Guest, Booking.primary_guest_id == Guest.id)
        .outerjoin(Stay, Stay.booking_id == Booking.id)
    )
    if preds:
        pred = and_(*preds)
        base = base.where(pred)
        count_stmt = count_stmt.where(pred)

    sort_col = {
        "created_at": Booking.created_at,
        "check_in_date": Booking.check_in_date,
        "check_out_date": Booking.check_out_date,
        "booking_reference": Booking.booking_reference,
    }[payload.sort_by]
    order_expr = sort_col.asc() if payload.sort_dir == "asc" else sort_col.desc()
    order_clauses: list[ColumnElement[Any]] = []
    if payload.booking_reference and payload.booking_reference.strip():
        exact = func.upper(Booking.booking_reference) == payload.booking_reference.strip().upper()
        order_clauses.append(exact.desc())
    order_clauses.extend([order_expr, Booking.id.asc()])

    total = db.scalar(count_stmt) or 0
    rows = db.execute(
        base.order_by(*order_clauses).offset(payload.offset).limit(payload.limit)
    ).all()

    booking_ids = [r[0] for r in rows]
    rooms_by_booking: dict[uuid.UUID, list[str]] = defaultdict(list)
    if booking_ids:
        alloc_rows = db.execute(
            select(RoomAllocation.booking_id, Room.room_number)
            .join(Room, RoomAllocation.room_id == Room.id)
            .where(RoomAllocation.booking_id.in_(booking_ids))
            .distinct()
            .order_by(Room.room_number.asc())
        ).all()
        for b_id, r_num in alloc_rows:
            rooms_by_booking[b_id].append(str(r_num))

    items = [
        ReservationStaySearchItem(
            booking_id=r[0],
            booking_reference=str(r[1]),
            booking_status=r[2],
            source=r[3],
            stay_id=r[4],
            stay_status=r[5],
            primary_guest_id=r[6],
            primary_guest_name=str(r[7]),
            room_numbers=rooms_by_booking[r[0]],
            check_in_date=r[8],
            check_out_date=r[9],
            guest_count=int(r[10]),
            created_at=r[11],
        )
        for r in rows
    ]
    return ReservationStaySearchResponse(
        total=int(total),
        limit=payload.limit,
        offset=payload.offset,
        items=items,
    )
