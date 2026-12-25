"""Pydantic schemas for reservations, walk-ins, room allocations, and stays."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    StayStatus,
)
from stayeasy.core.money import MoneyDecimal


class OccupantInput(BaseModel):
    guest_id: uuid.UUID | None = None
    full_name: str = Field(min_length=2, max_length=150)
    is_primary: bool = False


class BookingCreate(BaseModel):
    primary_guest_id: uuid.UUID
    room_id: uuid.UUID
    source: BookingSource = BookingSource.ADVANCE
    check_in_date: date
    check_out_date: date
    guest_count: int = Field(default=1, ge=1, le=20)
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    occupants: list[OccupantInput] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=1000)
    auto_check_in: bool = False

    @model_validator(mode="after")
    def validate_dates(self) -> "BookingCreate":
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be strictly after check_in_date.")
        if self.auto_check_in and self.source != BookingSource.WALK_IN:
            raise ValueError("auto_check_in is only allowed for walk_in bookings.")
        return self


class BookingCancelRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class CheckInRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)


class CheckOutRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)
    override_balance_check: bool = False


class StayExtendRequest(BaseModel):
    new_check_out_date: date
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    notes: str | None = Field(default=None, max_length=1000)


class RoomChangeRequest(BaseModel):
    new_room_id: uuid.UUID
    effective_date: date
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=200)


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
    expected_amount: Decimal
    notes: str | None
    cancelled_reason: str | None
    cancelled_at: datetime | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    occupants: list[OccupantResponse] = Field(default_factory=list)
    allocations: list[AllocationResponse] = Field(default_factory=list)
    stay: StayResponse | None = None
