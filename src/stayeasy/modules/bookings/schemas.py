"""Pydantic schemas for reservations, walk-ins, room allocations, and stays."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    StayStatus,
)
from stayeasy.core.money import MoneyDecimal
from stayeasy.core.text import require_text
from stayeasy.modules.guests.rules import normalize_guest_name


class OccupantInput(BaseModel):
    guest_id: uuid.UUID | None = None
    full_name: str = Field(min_length=2, max_length=150)
    is_primary: bool = False

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, value: str) -> str:
        normalize_guest_name(value)
        return value


class BookingCreate(BaseModel):
    primary_guest_id: uuid.UUID
    room_id: uuid.UUID
    source: BookingSource = BookingSource.DIRECT
    check_in_date: date
    check_out_date: date
    guest_count: int = Field(default=1, ge=1, le=20)
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    external_reference: str | None = Field(default=None, max_length=100)
    occupants: list[OccupantInput] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=1000)
    # Phase 08 owns actual check-in & occupancy; stays False by default.
    auto_check_in: bool = False

    @model_validator(mode="after")
    def validate_dates(self) -> "BookingCreate":
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be strictly after check_in_date.")
        if self.auto_check_in and self.source != BookingSource.WALK_IN:
            raise ValueError("auto_check_in is only allowed for walk_in bookings.")
        return self


class ReservationAmendRequest(BaseModel):
    """Controlled pre-check-in reservation amendment."""

    check_in_date: date | None = None
    check_out_date: date | None = None
    room_id: uuid.UUID | None = None
    guest_count: int | None = Field(default=None, ge=1, le=20)
    occupants: list[OccupantInput] | None = None
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    notes: str | None = Field(default=None, max_length=1000)
    reason: str = Field(min_length=2, max_length=500)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class BookingCancelRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class CheckInRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)


class CheckOutRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)
    override_balance_check: bool = False
    override_reason: str | None = Field(default=None, max_length=500)


class StayExtendRequest(BaseModel):
    new_check_out_date: date
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    notes: str | None = Field(default=None, max_length=1000)


class RoomChangeRequest(BaseModel):
    new_room_id: uuid.UUID
    effective_date: date
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=200)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class OccupantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    guest_id: uuid.UUID | None
    full_name: str
    is_primary: bool


class AllocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    room_id: uuid.UUID
    start_date: date
    end_date: date
    agreed_nightly_rate: Decimal
    status: AllocationStatus
    released_at: datetime | None
    release_reason: str | None
    created_at: datetime


class StayResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: StayStatus
    actual_check_in_at: datetime
    actual_check_out_at: datetime | None
    checked_in_by_id: uuid.UUID | None
    checked_out_by_id: uuid.UUID | None
    notes: str | None


class ReservationHistoryEntry(BaseModel):
    id: uuid.UUID
    action: str
    actor_id: uuid.UUID | None
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    correlation_id: str | None
    occurred_at: datetime


class BookingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_reference: str
    primary_guest_id: uuid.UUID
    source: BookingSource
    status: BookingStatus
    check_in_date: date
    check_out_date: date
    guest_count: int
    agreed_nightly_rate: Decimal
    currency_code: str
    expected_amount: Decimal
    external_reference: str | None
    notes: str | None
    confirmed_at: datetime | None
    confirmed_by_id: uuid.UUID | None
    cancelled_reason: str | None
    cancelled_at: datetime | None
    cancelled_by_id: uuid.UUID | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    occupants: list[OccupantResponse] = Field(default_factory=list)
    allocations: list[AllocationResponse] = Field(default_factory=list)
    stay: StayResponse | None = None
