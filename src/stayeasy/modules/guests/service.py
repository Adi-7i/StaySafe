"""Service layer for guest profile CRUD, search, and sensitive data masking."""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from stayeasy.core.exceptions import NotFoundError
from stayeasy.core.security import mask_identifier
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.guests.schemas import GuestCreate, GuestResponse, GuestUpdate
from stayeasy.modules.hotel.service import get_hotel


def to_guest_response(guest: Guest, *, include_sensitive: bool) -> GuestResponse:
    """Serialize a guest profile, masking ID references when caller lacks permission."""
    id_ref = guest.id_reference if include_sensitive else mask_identifier(guest.id_reference)
    id_masked = bool(guest.id_reference) and not include_sensitive
    return GuestResponse(
        id=guest.id,
        full_name=guest.full_name,
        phone=guest.phone,
        email=guest.email,
        id_type=guest.id_type,
        id_reference=id_ref,
        id_masked=id_masked,
        address=guest.address if include_sensitive else None,
        notes=guest.notes,
        created_at=guest.created_at,
        updated_at=guest.updated_at,
    )


def get_guest(db: Session, guest_id: uuid.UUID) -> Guest:
    guest = db.get(Guest, guest_id)
    if guest is None:
        raise NotFoundError("Guest not found.")
    return guest


def search_guests(
    db: Session,
    *,
    query: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Guest], int]:
    stmt = select(Guest)
    count_stmt = select(func.count(Guest.id))
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        predicate = or_(
            Guest.full_name.ilike(pattern),
            Guest.phone.ilike(pattern),
            Guest.email.ilike(pattern),
        )
        stmt = stmt.where(predicate)
        count_stmt = count_stmt.where(predicate)
    total = db.scalar(count_stmt) or 0
    items = list(db.scalars(stmt.order_by(Guest.full_name.asc()).offset(offset).limit(limit)))
    return items, total


def create_guest(db: Session, *, payload: GuestCreate, actor: AuthenticatedActor) -> Guest:
    hotel = get_hotel(db)
    guest = Guest(
        hotel_id=hotel.id,
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        email=payload.email.strip().lower() if payload.email else None,
        id_type=payload.id_type,
        id_reference=payload.id_reference.strip() if payload.id_reference else None,
        address=payload.address,
        notes=payload.notes,
        created_by_id=actor.user_id,
    )
    db.add(guest)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="guest.created",
        target_type="guest",
        target_id=guest.id,
        new_values={
            "full_name": guest.full_name,
            "phone": guest.phone,
            "id_type": guest.id_type,
            "id_reference": guest.id_reference,  # Redacted automatically by audit service
        },
    )
    db.commit()
    db.refresh(guest)
    return guest


def update_guest(
    db: Session,
    *,
    guest_id: uuid.UUID,
    payload: GuestUpdate,
    actor: AuthenticatedActor,
) -> Guest:
    guest = get_guest(db, guest_id)
    old_values = {
        "full_name": guest.full_name,
        "phone": guest.phone,
        "email": guest.email,
        "id_type": guest.id_type,
        "id_reference": guest.id_reference,
    }
    if payload.full_name is not None:
        guest.full_name = payload.full_name.strip()
    if "phone" in payload.model_fields_set:
        guest.phone = payload.phone.strip() if payload.phone else None
    if "email" in payload.model_fields_set:
        guest.email = payload.email.strip().lower() if payload.email else None
    if "id_type" in payload.model_fields_set:
        guest.id_type = payload.id_type
    if "id_reference" in payload.model_fields_set:
        guest.id_reference = payload.id_reference.strip() if payload.id_reference else None
    if "address" in payload.model_fields_set:
        guest.address = payload.address
    if "notes" in payload.model_fields_set:
        guest.notes = payload.notes
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="guest.updated",
        target_type="guest",
        target_id=guest.id,
        old_values=old_values,
        new_values={
            "full_name": guest.full_name,
            "phone": guest.phone,
            "email": guest.email,
            "id_type": guest.id_type,
            "id_reference": guest.id_reference,
        },
    )
    db.commit()
    db.refresh(guest)
    return guest


def can_view_sensitive_guest_data(actor: AuthenticatedActor) -> bool:
    return actor.has_permission(Permission.GUESTS_VIEW_SENSITIVE)
