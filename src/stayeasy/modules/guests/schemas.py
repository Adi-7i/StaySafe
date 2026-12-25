"""Pydantic schemas for guest profiles and permission-aware masking."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from stayeasy.core.constants import GuestIdType


class GuestCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    id_type: GuestIdType | None = None
    id_reference: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)


class GuestUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    id_type: GuestIdType | None = None
    id_reference: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)


class GuestResponse(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None
    id_type: GuestIdType | None
    id_reference: str | None
    id_masked: bool
    address: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
