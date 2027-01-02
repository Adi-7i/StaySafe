"""Pydantic schemas for stays, room assignments, walk-ins, transfers, and operations."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    OperationalState,
    StayAssignmentStatus,
    StayStatus,
)
from stayeasy.core.money import MoneyDecimal
from stayeasy.core.text import require_text
from stayeasy.modules.bookings.schemas import AllocationResponse, OccupantInput, OccupantResponse
from stayeasy.modules.guests.schemas import GuestCreate


class ReservationCheckInRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)


class WalkInCheckInRequest(BaseModel):
    """Atomic walk-in reservation + check-in request (existing OR new guest)."""

    primary_guest_id: uuid.UUID | None = None
    new_guest: GuestCreate | None = None
    room_id: uuid.UUID
    check_in_date: date
    check_out_date: date
    guest_count: int = Field(default=1, ge=1, le=20)
    occupants: list[OccupantInput] = Field(default_factory=list)
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    external_reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_guest_and_dates(self) -> "WalkInCheckInRequest":
        if (self.primary_guest_id is None) == (self.new_guest is None):
            raise ValueError("Provide exactly one of primary_guest_id or new_guest.")
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be strictly after check_in_date.")
        return self


class StayExtensionRequest(BaseModel):
    new_check_out_date: date
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    reason: str = Field(default="Guest requested stay extension", min_length=2, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class StayRoomTransferRequest(BaseModel):
    new_room_id: uuid.UUID
    effective_date: date | None = None
    nightly_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=200)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class StayCheckOutRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=1000)
    override_balance_check: bool = False
    override_reason: str | None = Field(default=None, max_length=500)


class StayGuestSummary(BaseModel):
    """Minimal operational guest context (no sensitive ID numbers or residential address)."""

    id: uuid.UUID
    full_name: str
    phone: str | None


class StayRoomAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    room_id: uuid.UUID
    room_number: str | None = None
    allocation_id: uuid.UUID
    status: StayAssignmentStatus
    assigned_at: datetime
    ended_at: datetime | None
    assigned_by_id: uuid.UUID | None
    ended_by_id: uuid.UUID | None
    change_reason: str | None


class StayDetailResponse(BaseModel):
    id: uuid.UUID
    hotel_id: uuid.UUID
    booking_id: uuid.UUID
    booking_reference: str
    source: BookingSource
    booking_status: BookingStatus
    status: StayStatus
    primary_guest: StayGuestSummary
    check_in_date: date
    check_out_date: date
    guest_count: int
    agreed_nightly_rate: Decimal
    currency_code: str
    expected_amount: Decimal
    actual_check_in_at: datetime
    actual_check_out_at: datetime | None
    checked_in_by_id: uuid.UUID | None
    checked_out_by_id: uuid.UUID | None
    current_room_id: uuid.UUID | None
    current_room_number: str | None
    is_overdue: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime
    occupants: list[OccupantResponse] = Field(default_factory=list)
    allocations: list[AllocationResponse] = Field(default_factory=list)
    room_assignments: list[StayRoomAssignmentResponse] = Field(default_factory=list)


class StayCheckOutResponse(BaseModel):
    stay: StayDetailResponse
    balance_status: Literal["confirmed", "unavailable"]
    outstanding_balance: Decimal | None
    rooms_moved_to_cleaning: list[uuid.UUID]


class StayHistoryEntry(BaseModel):
    id: uuid.UUID
    entry_type: Literal["lifecycle_audit", "room_assignment"]
    action: str
    actor_id: uuid.UUID | None
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    correlation_id: str | None
    occurred_at: datetime


class PlannedArrivalItem(BaseModel):
    booking_id: uuid.UUID
    booking_reference: str
    booking_status: BookingStatus
    source: BookingSource
    primary_guest: StayGuestSummary
    check_in_date: date
    check_out_date: date
    guest_count: int
    assigned_room_id: uuid.UUID | None
    assigned_room_number: str | None


class InHouseGuestItem(BaseModel):
    stay_id: uuid.UUID
    booking_id: uuid.UUID
    booking_reference: str
    source: BookingSource
    primary_guest: StayGuestSummary
    room_id: uuid.UUID | None
    room_number: str | None
    check_in_date: date
    check_out_date: date
    guest_count: int
    actual_check_in_at: datetime
    is_overdue: bool


class ActualDepartureItem(BaseModel):
    stay_id: uuid.UUID
    booking_id: uuid.UUID
    booking_reference: str
    primary_guest: StayGuestSummary
    check_in_date: date
    check_out_date: date
    actual_check_in_at: datetime
    actual_check_out_at: datetime
    checked_out_by_id: uuid.UUID | None


class OperationsArrivalsResponse(BaseModel):
    hotel_date: date
    hotel_timezone: str
    expected_arrivals: list[PlannedArrivalItem]
    actual_arrivals: list[InHouseGuestItem]


class OperationsDeparturesResponse(BaseModel):
    hotel_date: date
    hotel_timezone: str
    expected_departures: list[InHouseGuestItem]
    actual_departures: list[ActualDepartureItem]
    overdue_departures: list[InHouseGuestItem]


class RoomOccupancyItem(BaseModel):
    room_id: uuid.UUID
    room_number: str
    floor_id: uuid.UUID
    floor_number: int
    room_type_id: uuid.UUID
    room_type_code: str
    is_active: bool
    operational_state: OperationalState
    is_occupied: bool
    active_stay_id: uuid.UUID | None
    active_booking_reference: str | None
    planned_check_out_date: date | None
    is_overdue: bool
    has_active_reservation_today: bool
    reservation_allocation_status: AllocationStatus | None


class OperationsOccupancyResponse(BaseModel):
    as_of: datetime
    hotel_date: date
    hotel_timezone: str
    total_rooms: int
    active_rooms: int
    occupied_rooms: int
    reserved_not_occupied_rooms: int
    ready_unoccupied_rooms: int
    cleaning_rooms: int
    maintenance_rooms: int
    overdue_stays: int
    rooms: list[RoomOccupancyItem]
