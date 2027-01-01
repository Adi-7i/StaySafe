"""Banquet customer profiles and privacy-minimized booking contacts."""

import uuid
from contextlib import suppress

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from stayeasy.core.exceptions import BadRequestError, ConflictError, NotFoundError
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.banquet.booking_models import (
    CUSTOMER_AUDIT_TARGET,
    BanquetCustomer,
    CustomerKind,
)
from stayeasy.modules.banquet.booking_schemas import (
    Contact,
    ContactSnapshot,
    CustomerCreate,
    CustomerDetail,
    CustomerPatch,
    CustomerQuery,
    CustomerSummary,
)
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.hotel.models import Hotel
from stayeasy.modules.hotel.service import get_hotel

_PROPERTY = select(Hotel.id).scalar_subquery()
_DISPLAY_NAME = func.coalesce(
    BanquetCustomer.organization_name, Guest.full_name, BanquetCustomer.primary_name
)


def get_customer(
    db: Session,
    customer_id: uuid.UUID,
    *,
    lock: bool = False,
) -> tuple[BanquetCustomer, Guest | None]:
    query = (
        select(BanquetCustomer, Guest)
        .outerjoin(Guest, Guest.id == BanquetCustomer.guest_id)
        .where(BanquetCustomer.id == customer_id, BanquetCustomer.hotel_id == _PROPERTY)
    )
    if lock:
        query = query.with_for_update(of=BanquetCustomer).execution_options(populate_existing=True)
    row = db.execute(query).one_or_none()
    if row is None:
        raise NotFoundError("Banquet customer was not found.", code="banquet_customer_not_found")
    customer, guest = row
    return customer, guest


def _summary(customer: BanquetCustomer, guest: Guest | None) -> CustomerSummary:
    name = customer.organization_name or (guest.full_name if guest else customer.primary_name)
    if name is None:
        raise RuntimeError("The banquet customer has no name.")
    return CustomerSummary(
        id=customer.id, kind=customer.kind, display_name=name, guest_id=customer.guest_id
    )


def _contact(customer: BanquetCustomer, guest: Guest | None) -> ContactSnapshot:
    name, phone, email = (
        (guest.full_name, guest.phone_normalized or guest.phone, guest.email)
        if guest is not None
        else (customer.primary_name, customer.phone, customer.email)
    )
    if name is None or phone is None:
        raise ConflictError(
            "The customer needs a usable primary contact before booking.",
            code="banquet_contact_required",
        )
    try:
        primary = Contact(name=name, phone=phone, email=email)
    except ValueError as exc:
        raise ConflictError(
            "The customer needs a usable primary contact before booking.",
            code="banquet_contact_required",
        ) from exc
    alternate = None
    if customer.alternate_name is not None and customer.alternate_phone is not None:
        alternate = Contact(
            name=customer.alternate_name,
            phone=customer.alternate_phone,
            email=customer.alternate_email,
        )
    return ContactSnapshot(
        organization_name=customer.organization_name, primary=primary, alternate=alternate
    )


def booking_contact(db: Session, customer_id: uuid.UUID) -> ContactSnapshot:
    customer, guest = get_customer(db, customer_id)
    if guest is not None and guest.is_archived:
        raise ConflictError("The linked guest profile is archived.", code="banquet_guest_archived")
    return _contact(customer, guest)


def read_customer(db: Session, customer_id: uuid.UUID, *, include_contact: bool) -> CustomerDetail:
    customer, guest = get_customer(db, customer_id)
    contact = None
    address = None
    if include_contact:
        # A linked profile can be edited independently. Its existing bookings keep snapshots.
        with suppress(ConflictError):
            contact = _contact(customer, guest)
        address = guest.address if guest is not None else customer.address
    return CustomerDetail(
        **_summary(customer, guest).model_dump(), contact=contact, address=address
    )


def list_customers(db: Session, criteria: CustomerQuery) -> PageResponse[CustomerSummary]:
    query = (
        select(BanquetCustomer, Guest)
        .outerjoin(Guest, Guest.id == BanquetCustomer.guest_id)
        .where(BanquetCustomer.hotel_id == _PROPERTY)
    )
    if criteria.kind is not None:
        query = query.where(BanquetCustomer.kind == criteria.kind)
    if criteria.name is not None:
        query = query.where(_DISPLAY_NAME.icontains(criteria.name, autoescape=True))
    if criteria.phone is not None:
        query = query.where(
            or_(
                BanquetCustomer.phone == criteria.phone,
                BanquetCustomer.alternate_phone == criteria.phone,
                Guest.phone_normalized == criteria.phone,
            )
        )
    if criteria.email is not None:
        query = query.where(
            or_(
                BanquetCustomer.email == criteria.email,
                BanquetCustomer.alternate_email == criteria.email,
                Guest.email == criteria.email,
            )
        )
    total = (
        db.scalar(
            select(func.count()).select_from(
                query.with_only_columns(BanquetCustomer.id, maintain_column_froms=True).subquery()
            )
        )
        or 0
    )
    rows = db.execute(
        query.order_by(_DISPLAY_NAME, BanquetCustomer.id)
        .limit(criteria.limit)
        .offset(criteria.offset)
    ).all()
    return PageResponse(
        items=[_summary(customer, guest) for customer, guest in rows],
        total=total,
        limit=criteria.limit,
        offset=criteria.offset,
    )


def _contact_fields(primary: Contact | None, alternate: Contact | None) -> dict[str, str | None]:
    return {
        "primary_name": primary.name if primary else None,
        "phone": primary.phone if primary else None,
        "email": primary.email if primary else None,
        "alternate_name": alternate.name if alternate else None,
        "alternate_phone": alternate.phone if alternate else None,
        "alternate_email": alternate.email if alternate else None,
    }


def create_customer(
    db: Session, payload: CustomerCreate, actor: AuthenticatedActor
) -> CustomerSummary:
    hotel = get_hotel(db)
    guest = None
    if payload.guest_id is not None:
        guest = db.scalar(
            select(Guest).where(Guest.id == payload.guest_id, Guest.hotel_id == hotel.id)
        )
        if guest is None:
            raise NotFoundError("Linked guest was not found.", code="banquet_guest_not_found")
        if guest.is_archived:
            raise ConflictError(
                "The linked guest profile is archived.", code="banquet_guest_archived"
            )

    customer = BanquetCustomer(
        hotel_id=hotel.id,
        kind=payload.kind,
        guest_id=payload.guest_id,
        organization_name=payload.organization_name,
        address=payload.address,
        **_contact_fields(payload.primary, payload.alternate),
        created_by_id=actor.user_id,
        updated_by_id=actor.user_id,
    )
    _contact(customer, guest)
    db.add(customer)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="banquet.customer.created",
        target_type=CUSTOMER_AUDIT_TARGET,
        target_id=customer.id,
        new_values={
            "hotel_id": customer.hotel_id,
            "kind": customer.kind,
            "guest_id": customer.guest_id,
        },
    )
    return _summary(customer, guest)


def update_customer(
    db: Session,
    customer_id: uuid.UUID,
    payload: CustomerPatch,
    actor: AuthenticatedActor,
) -> CustomerSummary:
    customer, guest = get_customer(db, customer_id, lock=True)
    provided = payload.model_fields_set
    if guest is not None and provided.intersection({"primary", "address"}):
        raise BadRequestError(
            "Update the shared primary contact through the guest profile.",
            code="banquet_linked_contact_read_only",
        )
    if "organization_name" in provided and customer.kind != CustomerKind.ORGANIZATION:
        raise BadRequestError("Organization name applies only to organizational customers.")
    values: dict[str, str | None] = {}
    if "primary" in provided and payload.primary is not None:
        values.update(
            primary_name=payload.primary.name,
            phone=payload.primary.phone,
            email=payload.primary.email,
        )
    if "alternate" in provided:
        values.update(
            {
                key: value
                for key, value in _contact_fields(None, payload.alternate).items()
                if key.startswith("alternate_")
            }
        )
    if "organization_name" in provided:
        values["organization_name"] = payload.organization_name
    if "address" in provided:
        values["address"] = payload.address
    changes = {key: value for key, value in values.items() if getattr(customer, key) != value}
    if changes:
        for key, value in changes.items():
            setattr(customer, key, value)
        customer.updated_by_id = actor.user_id
        record_audit(
            db,
            actor_id=actor.user_id,
            action="banquet.customer.updated",
            target_type=CUSTOMER_AUDIT_TARGET,
            target_id=customer.id,
            new_values={"hotel_id": customer.hotel_id, "changed_fields": sorted(changes)},
        )
    return _summary(customer, guest)
