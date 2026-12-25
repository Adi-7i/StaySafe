"""HTTP routes for privacy-aware guest management and masked ID references.

NOTE: ID-proof image uploads, OCR, and external identity verification are
intentionally NOT implemented in Phase 06.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.guests.schemas import (
    GuestArchiveRequest,
    GuestCreate,
    GuestCreateResponse,
    GuestIdentificationCreate,
    GuestIdentificationResponse,
    GuestIdentificationUpdate,
    GuestResponse,
    GuestSearchRequest,
    GuestSummaryResponse,
    GuestUpdate,
)
from stayeasy.modules.guests.service import (
    add_guest_identification,
    archive_guest,
    can_view_sensitive_guest_data,
    create_guest,
    get_guest_audited,
    list_guest_identifications,
    list_guests_paginated,
    reactivate_guest,
    search_guests_body,
    to_guest_response,
    to_guest_summary,
    update_guest,
    update_guest_identification,
)

router = APIRouter(prefix="/guests", tags=["Guests"])


@router.get(
    "",
    response_model=PageResponse[GuestSummaryResponse],
    summary="List guest profiles (data-minimized summary view)",
)
def list_guests(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_READ))],
    is_archived: bool | None = Query(default=False),
    sort_by: Literal["full_name", "created_at"] = Query(default="full_name"),
    sort_dir: Literal["asc", "desc"] = Query(default="asc"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[GuestSummaryResponse]:
    guests, total = list_guests_paginated(
        db,
        is_archived=is_archived,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return PageResponse(
        items=[to_guest_summary(g) for g in guests],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/search",
    response_model=PageResponse[GuestSummaryResponse],
    summary="Search guests without placing personal data in URLs or logs",
)
def search_guests_route(
    payload: GuestSearchRequest,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_READ))],
) -> PageResponse[GuestSummaryResponse]:
    guests, total = search_guests_body(db, payload=payload)
    return PageResponse(
        items=[to_guest_summary(g) for g in guests],
        total=total,
        limit=payload.limit,
        offset=payload.offset,
    )


@router.post(
    "",
    response_model=GuestCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create reusable guest profile (returns non-blocking duplicate suggestions)",
)
def add_guest(
    payload: GuestCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_CREATE))],
) -> GuestCreateResponse:
    guest, duplicates = create_guest(db, payload=payload, actor=actor)
    return GuestCreateResponse(
        guest=to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor)),
        duplicate_suggestions=duplicates,
    )


@router.get("/{guest_id}", response_model=GuestResponse, summary="Get guest profile details")
def read_guest(
    guest_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_READ))],
) -> GuestResponse:
    guest, include_sensitive = get_guest_audited(db, guest_id=guest_id, actor=actor)
    return to_guest_response(guest, include_sensitive=include_sensitive)


@router.patch("/{guest_id}", response_model=GuestResponse, summary="Update guest profile")
def patch_guest(
    guest_id: uuid.UUID,
    payload: GuestUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_UPDATE))],
) -> GuestResponse:
    guest = update_guest(db, guest_id=guest_id, payload=payload, actor=actor)
    return to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor))


@router.post(
    "/{guest_id}/archive",
    response_model=GuestResponse,
    summary="Archive guest profile without deleting historical records",
)
def archive_guest_route(
    guest_id: uuid.UUID,
    payload: GuestArchiveRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_ARCHIVE))],
) -> GuestResponse:
    guest = archive_guest(db, guest_id=guest_id, reason=payload.reason, actor=actor)
    return to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor))


@router.post(
    "/{guest_id}/reactivate",
    response_model=GuestResponse,
    summary="Reactivate an archived guest profile",
)
def reactivate_guest_route(
    guest_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_REACTIVATE))
    ],
) -> GuestResponse:
    guest = reactivate_guest(db, guest_id=guest_id, actor=actor)
    return to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor))


@router.get(
    "/{guest_id}/identification",
    response_model=list[GuestIdentificationResponse],
    summary="List masked guest identification references",
)
def read_identifications(
    guest_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_IDENTITY_READ))
    ],
) -> list[GuestIdentificationResponse]:
    refs = list_guest_identifications(db, guest_id=guest_id)
    return [GuestIdentificationResponse.model_validate(r) for r in refs]


@router.post(
    "/{guest_id}/identification",
    response_model=GuestIdentificationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a masked guest identification reference",
)
def add_identification(
    guest_id: uuid.UUID,
    payload: GuestIdentificationCreate,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_IDENTITY_MANAGE))
    ],
) -> GuestIdentificationResponse:
    ref = add_guest_identification(db, guest_id=guest_id, payload=payload, actor=actor)
    return GuestIdentificationResponse.model_validate(ref)


@router.patch(
    "/{guest_id}/identification/{reference_id}",
    response_model=GuestIdentificationResponse,
    summary="Update a guest identification reference or verification status",
)
def patch_identification(
    guest_id: uuid.UUID,
    reference_id: uuid.UUID,
    payload: GuestIdentificationUpdate,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_IDENTITY_MANAGE))
    ],
) -> GuestIdentificationResponse:
    ref = update_guest_identification(
        db,
        guest_id=guest_id,
        reference_id=reference_id,
        payload=payload,
        actor=actor,
    )
    return GuestIdentificationResponse.model_validate(ref)
