"""Service layer for guest profiles, duplicate detection, archival, and masked IDs."""

import uuid
from typing import Literal

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from stayeasy.core.constants import IdVerificationStatus
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.security import mask_identifier
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.guests.models import Guest, GuestIdentificationReference
from stayeasy.modules.guests.rules import (
    classify_duplicate_match,
    mask_document_reference,
    normalize_email_address,
    normalize_guest_name,
    normalize_phone_number,
)
from stayeasy.modules.guests.schemas import (
    DuplicateCandidate,
    GuestCreate,
    GuestIdentificationCreate,
    GuestIdentificationUpdate,
    GuestResponse,
    GuestSearchRequest,
    GuestSummaryResponse,
    GuestUpdate,
)
from stayeasy.modules.hotel.service import get_hotel


def can_view_sensitive_guest_data(actor: AuthenticatedActor) -> bool:
    return actor.has_permission(Permission.GUESTS_READ_SENSITIVE)


def to_guest_summary(guest: Guest) -> GuestSummaryResponse:
    """Data-minimized serializer for lists, search, and duplicate suggestions."""
    return GuestSummaryResponse(
        id=guest.id,
        full_name=guest.full_name,
        phone=guest.phone,
        email=guest.email,
        nationality=guest.nationality,
        is_archived=guest.is_archived,
        created_at=guest.created_at,
        updated_at=guest.updated_at,
    )


def to_guest_response(guest: Guest, *, include_sensitive: bool) -> GuestResponse:
    """Serialize a guest profile, masking ID references & address without permission."""
    id_ref = guest.id_reference if include_sensitive else mask_identifier(guest.id_reference)
    id_masked = bool(guest.id_reference) and not include_sensitive
    return GuestResponse(
        id=guest.id,
        full_name=guest.full_name,
        phone=guest.phone,
        email=guest.email,
        nationality=guest.nationality,
        id_type=guest.id_type,
        id_reference=id_ref,
        id_masked=id_masked,
        address=guest.address if include_sensitive else None,
        notes=guest.notes,
        is_archived=bool(guest.is_archived),
        archived_at=guest.archived_at,
        archive_reason=guest.archive_reason,
        created_at=guest.created_at,
        updated_at=guest.updated_at,
    )


def get_guest(db: Session, guest_id: uuid.UUID) -> Guest:
    guest = db.get(Guest, guest_id)
    if guest is None:
        raise NotFoundError("Guest not found.")
    return guest


def get_guest_audited(
    db: Session,
    *,
    guest_id: uuid.UUID,
    actor: AuthenticatedActor,
) -> tuple[Guest, bool]:
    """Fetch guest and audit sensitive detail access when caller holds permission."""
    guest = get_guest(db, guest_id)
    include_sensitive = can_view_sensitive_guest_data(actor)
    if include_sensitive and (guest.id_reference or guest.address):
        record_audit(
            db,
            actor_id=actor.user_id,
            action="guest.sensitive_accessed",
            target_type="guest",
            target_id=guest.id,
            new_values={"fields": ["id_reference", "address"]},
        )
        db.commit()
    return guest, include_sensitive


def find_duplicate_candidates(
    db: Session,
    *,
    normalized_name: str,
    phone_normalized: str | None,
    email: str | None,
    exclude_guest_id: uuid.UUID | None = None,
    limit: int = 10,
) -> list[DuplicateCandidate]:
    """Return likely duplicate profiles without auto-merging."""
    clauses = [Guest.normalized_name == normalized_name]
    if phone_normalized:
        clauses.append(Guest.phone_normalized == phone_normalized)
    if email:
        clauses.append(Guest.email == email)

    stmt = select(Guest).where(or_(*clauses))
    if exclude_guest_id is not None:
        stmt = stmt.where(Guest.id != exclude_guest_id)
    candidates = list(db.scalars(stmt.limit(limit * 2)).all())

    results: list[DuplicateCandidate] = []
    for cand in candidates:
        match_type, reasons = classify_duplicate_match(
            target_norm_name=normalized_name,
            target_norm_phone=phone_normalized,
            target_email=email,
            cand_norm_name=cand.normalized_name,
            cand_norm_phone=cand.phone_normalized,
            cand_email=cand.email,
        )
        if match_type is not None:
            results.append(
                DuplicateCandidate(
                    guest=to_guest_summary(cand),
                    match_type=match_type,
                    matched_on=reasons,
                )
            )
    results.sort(key=lambda item: (0 if item.match_type == "exact" else 1, item.guest.full_name))
    return results[:limit]


def list_guests_paginated(
    db: Session,
    *,
    is_archived: bool | None = False,
    sort_by: Literal["full_name", "created_at"] = "full_name",
    sort_dir: Literal["asc", "desc"] = "asc",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Guest], int]:
    stmt = select(Guest)
    count_stmt = select(func.count(Guest.id))
    if is_archived is not None:
        stmt = stmt.where(Guest.is_archived.is_(is_archived))
        count_stmt = count_stmt.where(Guest.is_archived.is_(is_archived))
    order_col = Guest.full_name if sort_by == "full_name" else Guest.created_at
    primary_order = order_col.asc() if sort_dir == "asc" else order_col.desc()
    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(stmt.order_by(primary_order, Guest.id.asc()).offset(offset).limit(limit))
    )
    return items, total


def search_guests_body(
    db: Session,
    *,
    payload: GuestSearchRequest,
) -> tuple[list[Guest], int]:
    """Parameterized body-based guest search (keeps PII out of URLs/logs)."""
    stmt = select(Guest)
    count_stmt = select(func.count(Guest.id))

    if payload.guest_id is not None:
        stmt = stmt.where(Guest.id == payload.guest_id)
        count_stmt = count_stmt.where(Guest.id == payload.guest_id)
    if payload.is_archived is not None:
        stmt = stmt.where(Guest.is_archived.is_(payload.is_archived))
        count_stmt = count_stmt.where(Guest.is_archived.is_(payload.is_archived))
    if payload.full_name and payload.full_name.strip():
        pattern = f"%{payload.full_name.strip().lower()}%"
        stmt = stmt.where(Guest.normalized_name.ilike(pattern))
        count_stmt = count_stmt.where(Guest.normalized_name.ilike(pattern))
    if payload.phone and payload.phone.strip():
        raw_phone = payload.phone.strip()
        try:
            norm_phone = normalize_phone_number(raw_phone)
        except ValueError:
            norm_phone = None
        phone_pred = (
            or_(Guest.phone_normalized == norm_phone, Guest.phone.ilike(f"%{raw_phone}%"))
            if norm_phone
            else Guest.phone.ilike(f"%{raw_phone}%")
        )
        stmt = stmt.where(phone_pred)
        count_stmt = count_stmt.where(phone_pred)
    if payload.email and payload.email.strip():
        pattern = f"%{payload.email.strip().lower()}%"
        stmt = stmt.where(Guest.email.ilike(pattern))
        count_stmt = count_stmt.where(Guest.email.ilike(pattern))
    if payload.query and payload.query.strip():
        q = payload.query.strip()
        pattern = f"%{q.lower()}%"
        try:
            q_phone = normalize_phone_number(q)
        except ValueError:
            q_phone = None
        preds: list[ColumnElement[bool]] = [
            Guest.normalized_name.ilike(pattern),
            Guest.phone.ilike(f"%{q}%"),
            Guest.email.ilike(pattern),
        ]
        if q_phone:
            preds.append(Guest.phone_normalized == q_phone)
        predicate = or_(*preds)
        stmt = stmt.where(predicate)
        count_stmt = count_stmt.where(predicate)

    order_col = Guest.full_name if payload.sort_by == "full_name" else Guest.created_at
    primary_order = order_col.asc() if payload.sort_dir == "asc" else order_col.desc()
    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(
            stmt.order_by(primary_order, Guest.id.asc()).offset(payload.offset).limit(payload.limit)
        ).all()
    )
    return items, total


def create_guest(
    db: Session,
    *,
    payload: GuestCreate,
    actor: AuthenticatedActor,
) -> tuple[Guest, list[DuplicateCandidate]]:
    hotel = get_hotel(db)
    norm_name = normalize_guest_name(payload.full_name)
    norm_phone = normalize_phone_number(payload.phone)
    norm_email = normalize_email_address(payload.email)
    # Never persist raw inline ID references; mask before storing when supplied.
    masked_legacy_ref = (
        mask_document_reference(payload.id_reference) if payload.id_reference else None
    )

    duplicates = find_duplicate_candidates(
        db,
        normalized_name=norm_name,
        phone_normalized=norm_phone,
        email=norm_email,
    )

    guest = Guest(
        hotel_id=hotel.id,
        full_name=" ".join(payload.full_name.strip().split()),
        normalized_name=norm_name,
        phone=payload.phone.strip() if payload.phone else None,
        phone_normalized=norm_phone,
        email=norm_email,
        nationality=payload.nationality.strip() if payload.nationality else None,
        id_type=payload.id_type,
        id_reference=masked_legacy_ref,
        address=payload.address,
        notes=payload.notes,
        is_archived=False,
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
            "has_phone": guest.phone_normalized is not None,
            "has_email": guest.email is not None,
            "has_id_type": guest.id_type is not None,
            "duplicate_count": len(duplicates),
        },
    )
    db.commit()
    db.refresh(guest)
    return guest, duplicates


def update_guest(
    db: Session,
    *,
    guest_id: uuid.UUID,
    payload: GuestUpdate,
    actor: AuthenticatedActor,
) -> Guest:
    guest = get_guest(db, guest_id)
    changed_fields = sorted(payload.model_fields_set)
    if payload.full_name is not None:
        guest.full_name = " ".join(payload.full_name.strip().split())
        guest.normalized_name = normalize_guest_name(payload.full_name)
    if "phone" in payload.model_fields_set:
        guest.phone = payload.phone.strip() if payload.phone else None
        guest.phone_normalized = normalize_phone_number(payload.phone)
    if "email" in payload.model_fields_set:
        guest.email = normalize_email_address(payload.email)
    if "nationality" in payload.model_fields_set:
        guest.nationality = payload.nationality.strip() if payload.nationality else None
    if "id_type" in payload.model_fields_set:
        guest.id_type = payload.id_type
    if "id_reference" in payload.model_fields_set:
        guest.id_reference = (
            mask_document_reference(payload.id_reference) if payload.id_reference else None
        )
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
        new_values={"changed_fields": changed_fields},
    )
    db.commit()
    db.refresh(guest)
    return guest


def archive_guest(
    db: Session,
    *,
    guest_id: uuid.UUID,
    reason: str,
    actor: AuthenticatedActor,
) -> Guest:
    guest = get_guest(db, guest_id)
    if guest.is_archived:
        raise ConflictError("Guest profile is already archived.", code="guest_already_archived")
    now = utc_now()
    guest.is_archived = True
    guest.archived_at = now
    guest.archived_by_id = actor.user_id
    guest.archive_reason = reason.strip()
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="guest.archived",
        target_type="guest",
        target_id=guest.id,
        old_values={"is_archived": False},
        new_values={"is_archived": True, "reason": reason.strip(), "archived_at": now},
    )
    db.commit()
    db.refresh(guest)
    return guest


def reactivate_guest(
    db: Session,
    *,
    guest_id: uuid.UUID,
    actor: AuthenticatedActor,
) -> Guest:
    guest = get_guest(db, guest_id)
    if not guest.is_archived:
        raise ConflictError("Guest profile is already active.", code="guest_already_active")
    guest.is_archived = False
    guest.archived_at = None
    guest.archived_by_id = None
    guest.archive_reason = None
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="guest.reactivated",
        target_type="guest",
        target_id=guest.id,
        old_values={"is_archived": True},
        new_values={"is_archived": False},
    )
    db.commit()
    db.refresh(guest)
    return guest


def _ensure_can_set_verification_status(
    *,
    actor: AuthenticatedActor,
    target_status: IdVerificationStatus,
) -> None:
    if target_status in (
        IdVerificationStatus.VERIFIED,
        IdVerificationStatus.REJECTED,
    ) and not actor.has_permission(Permission.GUESTS_READ_SENSITIVE):
        raise ForbiddenError(
            "Authorized verification permission ('guests.read_sensitive') is required "
            "to verify or reject identification documents.",
            code="insufficient_permissions",
        )


def list_guest_identifications(
    db: Session,
    *,
    guest_id: uuid.UUID,
) -> list[GuestIdentificationReference]:
    get_guest(db, guest_id)
    return list(
        db.scalars(
            select(GuestIdentificationReference)
            .where(GuestIdentificationReference.guest_id == guest_id)
            .order_by(GuestIdentificationReference.created_at.desc())
        ).all()
    )


def add_guest_identification(
    db: Session,
    *,
    guest_id: uuid.UUID,
    payload: GuestIdentificationCreate,
    actor: AuthenticatedActor,
) -> GuestIdentificationReference:
    guest = get_guest(db, guest_id)
    _ensure_can_set_verification_status(actor=actor, target_status=payload.verification_status)
    masked = mask_document_reference(payload.document_reference)
    now = utc_now()
    is_verified = payload.verification_status == IdVerificationStatus.VERIFIED
    ref = GuestIdentificationReference(
        hotel_id=guest.hotel_id,
        guest_id=guest.id,
        document_type=payload.document_type,
        masked_reference=masked,
        verification_status=payload.verification_status,
        verified_at=now if is_verified else None,
        verified_by_id=actor.user_id if is_verified else None,
        recorded_by_id=actor.user_id,
        notes=payload.notes,
    )
    db.add(ref)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="guest.identification_added",
        target_type="guest",
        target_id=guest.id,
        new_values={
            "reference_id": ref.id,
            "document_type": ref.document_type,
            "verification_status": ref.verification_status,
        },
    )
    db.commit()
    db.refresh(ref)
    return ref


def update_guest_identification(
    db: Session,
    *,
    guest_id: uuid.UUID,
    reference_id: uuid.UUID,
    payload: GuestIdentificationUpdate,
    actor: AuthenticatedActor,
) -> GuestIdentificationReference:
    get_guest(db, guest_id)
    ref = db.scalar(
        select(GuestIdentificationReference).where(
            GuestIdentificationReference.id == reference_id,
            GuestIdentificationReference.guest_id == guest_id,
        )
    )
    if ref is None:
        raise NotFoundError("Guest identification reference not found.")
    if payload.verification_status is not None:
        _ensure_can_set_verification_status(actor=actor, target_status=payload.verification_status)
        if (
            payload.verification_status == IdVerificationStatus.UNVERIFIED
            and ref.verification_status == IdVerificationStatus.VERIFIED
        ):
            raise BadRequestError(
                "Verified identification references cannot revert to unverified directly."
            )

    old_status = ref.verification_status
    if payload.document_reference is not None:
        ref.masked_reference = mask_document_reference(payload.document_reference)
    if payload.verification_status is not None:
        ref.verification_status = payload.verification_status
        if payload.verification_status == IdVerificationStatus.VERIFIED:
            ref.verified_at = utc_now()
            ref.verified_by_id = actor.user_id
    if "notes" in payload.model_fields_set:
        ref.notes = payload.notes

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="guest.identification_updated",
        target_type="guest",
        target_id=guest_id,
        old_values={"reference_id": ref.id, "verification_status": old_status},
        new_values={"reference_id": ref.id, "verification_status": ref.verification_status},
    )
    db.commit()
    db.refresh(ref)
    return ref
