"""HTTP routes for guest profiles."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.guests.schemas import GuestCreate, GuestResponse, GuestUpdate
from stayeasy.modules.guests.service import (
    can_view_sensitive_guest_data,
    create_guest,
    get_guest,
    search_guests,
    to_guest_response,
    update_guest,
)

router = APIRouter(prefix="/guests", tags=["Guests"])


@router.get("", response_model=PageResponse[GuestResponse], summary="Search guest profiles")
def list_guests(
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_VIEW))],
    q: str | None = Query(default=None, max_length=150),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[GuestResponse]:
    guests, total = search_guests(db, query=q, limit=limit, offset=offset)
    include_sensitive = can_view_sensitive_guest_data(actor)
    return PageResponse(
        items=[to_guest_response(g, include_sensitive=include_sensitive) for g in guests],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{guest_id}", response_model=GuestResponse, summary="Get guest profile")
def read_guest(
    guest_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_VIEW))],
) -> GuestResponse:
    guest = get_guest(db, guest_id)
    return to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor))


@router.post(
    "",
    response_model=GuestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create guest profile",
)
def add_guest(
    payload: GuestCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_MANAGE))],
) -> GuestResponse:
    guest = create_guest(db, payload=payload, actor=actor)
    return to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor))


@router.patch("/{guest_id}", response_model=GuestResponse, summary="Update guest profile")
def patch_guest(
    guest_id: uuid.UUID,
    payload: GuestUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.GUESTS_MANAGE))],
) -> GuestResponse:
    guest = update_guest(db, guest_id=guest_id, payload=payload, actor=actor)
    return to_guest_response(guest, include_sensitive=can_view_sensitive_guest_data(actor))
