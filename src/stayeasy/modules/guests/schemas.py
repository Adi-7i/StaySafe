"""Pydantic schemas for privacy-aware guest profiles, search, duplicates, and IDs."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stayeasy.core.constants import GuestIdType, IdVerificationStatus
from stayeasy.core.text import require_text
from stayeasy.modules.guests.rules import (
    mask_document_reference,
    normalize_email_address,
    normalize_guest_name,
    normalize_phone_number,
)


class GuestCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    nationality: str | None = Field(default=None, max_length=80)
    # Optional legacy inline reference (masked immediately if supplied).
    id_type: GuestIdType | None = None
    id_reference: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, value: str) -> str:
        normalize_guest_name(value)
        return value

    @field_validator("id_reference")
    @classmethod
    def check_id_reference(cls, value: str | None) -> str | None:
        if value:
            mask_document_reference(value)
        return value

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str | None) -> str | None:
        if value is not None and value.strip():
            normalize_phone_number(value)
        return value.strip() if value and value.strip() else None

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str | None) -> str | None:
        return normalize_email_address(value)


class GuestUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    nationality: str | None = Field(default=None, max_length=80)
    id_type: GuestIdType | None = None
    id_reference: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, value: str | None) -> str | None:
        if value is not None:
            normalize_guest_name(value)
        return value

    @field_validator("id_reference")
    @classmethod
    def check_id_reference(cls, value: str | None) -> str | None:
        if value:
            mask_document_reference(value)
        return value

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str | None) -> str | None:
        if value is not None and value.strip():
            normalize_phone_number(value)
        return value.strip() if value and value.strip() else None

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str | None) -> str | None:
        return normalize_email_address(value)


class GuestArchiveRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class GuestSummaryResponse(BaseModel):
    """Data-minimized guest view for listings and search (no raw IDs or addresses)."""

    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None
    nationality: str | None
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class GuestResponse(BaseModel):
    """Detailed guest response with permission-aware sensitive-field masking."""

    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None
    nationality: str | None
    id_type: GuestIdType | None
    id_reference: str | None
    id_masked: bool
    address: str | None
    notes: str | None
    is_archived: bool
    archived_at: datetime | None
    archive_reason: str | None
    created_at: datetime
    updated_at: datetime


class DuplicateCandidate(BaseModel):
    guest: GuestSummaryResponse
    match_type: Literal["exact", "possible"]
    matched_on: list[str]


class GuestCreateResponse(BaseModel):
    """Created guest paired with non-blocking duplicate suggestions (never auto-merged)."""

    guest: GuestResponse
    duplicate_suggestions: list[DuplicateCandidate] = Field(default_factory=list)


class GuestSearchRequest(BaseModel):
    """Body-based search preventing PII from appearing in URLs or proxy access logs."""

    guest_id: uuid.UUID | None = None
    query: str | None = Field(default=None, max_length=150)
    full_name: str | None = Field(default=None, max_length=150)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    is_archived: bool | None = False
    sort_by: Literal["full_name", "created_at"] = "full_name"
    sort_dir: Literal["asc", "desc"] = "asc"
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class GuestIdentificationCreate(BaseModel):
    """Records ONLY masked document references (raw ID numbers are masked immediately)."""

    document_type: GuestIdType
    document_reference: str = Field(min_length=4, max_length=64)
    verification_status: IdVerificationStatus = IdVerificationStatus.UNVERIFIED
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("document_reference")
    @classmethod
    def check_reference(cls, value: str) -> str:
        # Validate length/content; masking runs again in service before DB persistence.
        mask_document_reference(value)
        return value


class GuestIdentificationUpdate(BaseModel):
    document_reference: str | None = Field(default=None, min_length=4, max_length=64)
    verification_status: IdVerificationStatus | None = None
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("document_reference")
    @classmethod
    def check_reference(cls, value: str | None) -> str | None:
        if value is not None:
            mask_document_reference(value)
        return value


class GuestIdentificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    guest_id: uuid.UUID
    document_type: GuestIdType
    masked_reference: str
    verification_status: IdVerificationStatus
    verified_at: datetime | None
    verified_by_id: uuid.UUID | None
    recorded_by_id: uuid.UUID | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
