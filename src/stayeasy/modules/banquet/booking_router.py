"""Banquet customer, booking and event operations."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import list_audit_logs
from stayeasy.modules.banquet import bookings, customers, financials
from stayeasy.modules.banquet.booking_models import (
    BOOKING_AUDIT_TARGET,
    BanquetBooking,
    BookingState,
)
from stayeasy.modules.banquet.booking_schemas import (
    BookingCreate,
    BookingDetail,
    BookingHistoryEntry,
    BookingPatch,
    BookingQuery,
    BookingSummary,
    ChangeHallRequest,
    ConfirmRequest,
    ContactSnapshot,
    CustomerCreate,
    CustomerDetail,
    CustomerPatch,
    CustomerQuery,
    CustomerSummary,
    ExtendRequest,
    RescheduleRequest,
)
from stayeasy.modules.banquet.mutations import IdempotencyKey, perform_mutation
from stayeasy.modules.banquet.schemas import ReasonRequest
from stayeasy.modules.hotel.models import Hotel

router = APIRouter(prefix="/banquet", tags=["Banquet bookings and customers"])

CustomerReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_CUSTOMERS_READ))
]
CustomerCreator = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_CUSTOMERS_CREATE))
]
CustomerEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_CUSTOMERS_UPDATE))
]
BookingReader = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_READ))
]
BookingCreator = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_CREATE))
]
BookingEditor = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_UPDATE))
]
BookingConfirmer = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_CONFIRM))
]
BookingRescheduler = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_RESCHEDULE))
]
HallMover = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_CHANGE_HALL))
]
BookingExtender = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_EXTEND))
]
BookingCanceller = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_BOOKINGS_CANCEL))
]
EventStarter = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_EVENTS_START))
]
EventCompleter = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_EVENTS_COMPLETE))
]
BookingFilters = Annotated[BookingQuery, Query()]

_require_contact_read = require_permissions(Permission.BANQUET_CUSTOMERS_CONTACTS_READ)
_require_customer_read = require_permissions(Permission.BANQUET_CUSTOMERS_READ)
_require_confirmation = require_permissions(Permission.BANQUET_BOOKINGS_CONFIRM)
_require_guest_read = require_permissions(Permission.GUESTS_READ)


@router.get("/customers", summary="Search banquet customers")
def list_customers(
    request: Request,
    db: DbSession,
    actor: CustomerReader,
    criteria: Annotated[CustomerQuery, Query()],
) -> PageResponse[CustomerSummary]:
    if criteria.phone is not None or criteria.email is not None:
        _require_contact_read(request, actor, db)
    return customers.list_customers(db, criteria)


@router.post("/customers", status_code=201, summary="Register a banquet customer")
def create_customer(
    request: Request,
    db: DbSession,
    actor: CustomerCreator,
    payload: CustomerCreate,
    key: IdempotencyKey,
) -> CustomerSummary:
    if payload.guest_id is not None:
        _require_guest_read(request, actor, db)
    return perform_mutation(
        db,
        actor,
        key,
        "cust:create",
        None,
        payload,
        CustomerSummary,
        lambda: customers.create_customer(db, payload, actor),
        response_status=201,
    )


@router.get("/customers/{customer_id}", summary="Get a banquet customer")
def get_customer(db: DbSession, actor: CustomerReader, customer_id: uuid.UUID) -> CustomerDetail:
    return customers.read_customer(
        db,
        customer_id,
        include_contact=actor.has_permission(Permission.BANQUET_CUSTOMERS_CONTACTS_READ),
    )


@router.patch("/customers/{customer_id}", summary="Update a banquet customer")
def update_customer(
    db: DbSession,
    actor: CustomerEditor,
    customer_id: uuid.UUID,
    payload: CustomerPatch,
    key: IdempotencyKey,
) -> CustomerSummary:
    return perform_mutation(
        db,
        actor,
        key,
        "cust:update",
        customer_id,
        payload,
        CustomerSummary,
        lambda: customers.update_customer(db, customer_id, payload, actor),
    )


def _booking_page(
    db: DbSession,
    criteria: BookingQuery,
    customer_id: uuid.UUID | None = None,
) -> PageResponse[BookingSummary]:
    query = select(BanquetBooking).where(
        BanquetBooking.hotel_id == select(Hotel.id).scalar_subquery()
    )
    for column, value in (
        (BanquetBooking.reference, criteria.reference.upper() if criteria.reference else None),
        (BanquetBooking.customer_id, customer_id),
        (BanquetBooking.hall_id, criteria.hall_id),
        (BanquetBooking.event_type_id, criteria.event_type_id),
        (BanquetBooking.status, criteria.status),
        (BanquetBooking.source, criteria.source),
    ):
        if value is not None:
            query = query.where(column == value)
    if criteria.event_name is not None:
        query = query.where(
            BanquetBooking.event_name.icontains(criteria.event_name, autoescape=True)
        )
    if criteria.customer_name is not None:
        query = query.where(
            or_(
                BanquetBooking.contact_snapshot["primary"]["name"]
                .as_string()
                .icontains(criteria.customer_name, autoescape=True),
                BanquetBooking.contact_snapshot["organization_name"]
                .as_string()
                .icontains(criteria.customer_name, autoescape=True),
            )
        )
    for field, value in (("phone", criteria.phone), ("email", criteria.email)):
        if value is not None:
            query = query.where(
                or_(
                    BanquetBooking.contact_snapshot["primary"][field].as_string() == value,
                    BanquetBooking.contact_snapshot["alternate"][field].as_string() == value,
                )
            )
    if criteria.start_at is not None and criteria.end_at is not None:
        query = query.where(
            BanquetBooking.start_at < criteria.end_at, BanquetBooking.end_at > criteria.start_at
        )
    if criteria.upcoming:
        query = query.where(
            BanquetBooking.start_at >= utc_now(),
            BanquetBooking.status.in_((BookingState.PROVISIONAL, BookingState.CONFIRMED)),
        )
    total = (
        db.scalar(
            select(func.count()).select_from(query.with_only_columns(BanquetBooking.id).subquery())
        )
        or 0
    )
    rows = db.scalars(
        query.order_by(BanquetBooking.start_at, BanquetBooking.id)
        .limit(criteria.limit)
        .offset(criteria.offset)
    )
    return PageResponse(
        items=[BookingSummary.model_validate(row) for row in rows],
        total=total,
        limit=criteria.limit,
        offset=criteria.offset,
    )


def _authorize_booking_filters(
    request: Request,
    actor: AuthenticatedActor,
    db: DbSession,
    criteria: BookingQuery,
) -> None:
    if (
        criteria.customer_name is not None
        or criteria.phone is not None
        or criteria.email is not None
    ):
        _require_customer_read(request, actor, db)
    if criteria.phone is not None or criteria.email is not None:
        _require_contact_read(request, actor, db)


@router.get("/bookings", summary="Search banquet bookings")
def list_bookings(
    request: Request,
    db: DbSession,
    actor: BookingReader,
    criteria: BookingFilters,
) -> PageResponse[BookingSummary]:
    _authorize_booking_filters(request, actor, db, criteria)
    return _booking_page(db, criteria)


@router.get("/customers/{customer_id}/bookings", summary="List a customer's banquet bookings")
def list_customer_bookings(
    request: Request,
    db: DbSession,
    actor: BookingReader,
    customer_id: uuid.UUID,
    criteria: BookingFilters,
) -> PageResponse[BookingSummary]:
    _require_customer_read(request, actor, db)
    _authorize_booking_filters(request, actor, db, criteria)
    customers.get_customer(db, customer_id)
    return _booking_page(db, criteria, customer_id)


@router.post("/bookings", status_code=201, summary="Create a provisional or confirmed booking")
def create_booking(
    request: Request,
    db: DbSession,
    actor: BookingCreator,
    payload: BookingCreate,
    key: IdempotencyKey,
) -> BookingDetail:
    if payload.status == BookingState.CONFIRMED:
        _require_confirmation(request, actor, db)
    return perform_mutation(
        db,
        actor,
        key,
        "book:create",
        None,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(bookings.create_booking(db, payload, actor)),
        response_status=201,
    )


@router.get("/bookings/{booking_id}", summary="Get a banquet booking")
def get_booking(db: DbSession, actor: BookingReader, booking_id: uuid.UUID) -> BookingDetail:
    booking = bookings.get_booking(db, booking_id)
    result = BookingDetail.model_validate(booking)
    if actor.has_permission(Permission.BANQUET_FINANCIAL_READ):
        account = financials.find_account(db, booking.id)
        if account is not None:
            result.financial_settlement = financials.balance_for(db, booking, account).settlement
    return result


@router.get("/bookings/{booking_id}/contact", summary="Read the original booking contact")
def get_booking_contact(
    request: Request,
    db: DbSession,
    actor: BookingReader,
    booking_id: uuid.UUID,
) -> ContactSnapshot:
    _require_contact_read(request, actor, db)
    return ContactSnapshot.model_validate(bookings.get_booking(db, booking_id).contact_snapshot)


@router.patch("/bookings/{booking_id}", summary="Amend banquet event details")
def update_booking(
    db: DbSession,
    actor: BookingEditor,
    booking_id: uuid.UUID,
    payload: BookingPatch,
    key: IdempotencyKey,
) -> BookingDetail:
    return perform_mutation(
        db,
        actor,
        key,
        "book:update",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(
            bookings.update_booking(db, booking_id, payload, actor)
        ),
    )


@router.post("/bookings/{booking_id}/confirm", summary="Confirm a provisional booking")
def confirm_booking(
    db: DbSession,
    actor: BookingConfirmer,
    booking_id: uuid.UUID,
    payload: ConfirmRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    return perform_mutation(
        db,
        actor,
        key,
        "book:confirm",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(
            bookings.confirm_booking(db, booking_id, payload.rate_id, actor)
        ),
    )


@router.post("/bookings/{booking_id}/reschedule", summary="Reschedule a banquet booking")
def reschedule(
    db: DbSession,
    actor: BookingRescheduler,
    booking_id: uuid.UUID,
    payload: RescheduleRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    financials.authorize_amendment(payload.financial_change, actor)
    return perform_mutation(
        db,
        actor,
        key,
        "book:reschedule",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(bookings.reschedule(db, booking_id, payload, actor)),
    )


@router.post(
    "/bookings/{booking_id}/change-hall", summary="Move a pre-event booking to another hall"
)
def change_hall(
    db: DbSession,
    actor: HallMover,
    booking_id: uuid.UUID,
    payload: ChangeHallRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    financials.authorize_amendment(payload.financial_change, actor)
    return perform_mutation(
        db,
        actor,
        key,
        "book:move",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(bookings.change_hall(db, booking_id, payload, actor)),
    )


@router.post("/bookings/{booking_id}/extend", summary="Extend the planned event end")
def extend(
    db: DbSession,
    actor: BookingExtender,
    booking_id: uuid.UUID,
    payload: ExtendRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    financials.authorize_amendment(payload.financial_change, actor)
    return perform_mutation(
        db,
        actor,
        key,
        "book:extend",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(bookings.extend(db, booking_id, payload, actor)),
    )


@router.post("/bookings/{booking_id}/start", summary="Record actual event commencement")
def start(
    db: DbSession,
    actor: EventStarter,
    booking_id: uuid.UUID,
    payload: ReasonRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    return perform_mutation(
        db,
        actor,
        key,
        "book:start",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(
            bookings.start_event(db, booking_id, actor, reason=payload.reason)
        ),
    )


@router.post("/bookings/{booking_id}/complete", summary="Record actual event completion")
def complete(
    db: DbSession,
    actor: EventCompleter,
    booking_id: uuid.UUID,
    payload: ReasonRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    return perform_mutation(
        db,
        actor,
        key,
        "book:complete",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(
            bookings.complete_event(db, booking_id, actor, reason=payload.reason)
        ),
    )


@router.post("/bookings/{booking_id}/cancel", summary="Cancel a pre-event booking")
def cancel(
    db: DbSession,
    actor: BookingCanceller,
    booking_id: uuid.UUID,
    payload: ReasonRequest,
    key: IdempotencyKey,
) -> BookingDetail:
    return perform_mutation(
        db,
        actor,
        key,
        "book:cancel",
        booking_id,
        payload,
        BookingDetail,
        lambda: BookingDetail.model_validate(
            bookings.cancel_booking(db, booking_id, actor, reason=payload.reason)
        ),
    )


@router.get("/bookings/{booking_id}/history", summary="Read protected booking history")
def history(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor,
        Depends(
            require_permissions(
                Permission.BANQUET_BOOKINGS_READ, Permission.BANQUET_BOOKINGS_HISTORY_READ
            )
        ),
    ],
    booking_id: uuid.UUID,
    page: Annotated[PageParams, Query()],
) -> PageResponse[BookingHistoryEntry]:
    bookings.get_booking(db, booking_id)
    rows, total = list_audit_logs(
        db,
        target_type=BOOKING_AUDIT_TARGET,
        target_id=str(booking_id),
        limit=page.limit,
        offset=page.offset,
    )
    return PageResponse(
        items=[BookingHistoryEntry.model_validate(row) for row in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )
