"""Pydantic schemas for reception dashboard, floor-wise overview, occupancy & search."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    OperationalState,
    StayStatus,
)
from stayeasy.modules.availability.schemas import AvailabilitySummaryResponse
from stayeasy.modules.stays.schemas import OperationsOccupancyResponse


class DashboardFinancialSummary(BaseModel):
    """Daily recorded collections (returned ONLY with dashboard.financial.read)."""

    currency_code: str
    gross_receipts_today: Decimal
    completed_refunds_today: Decimal
    payment_reversals_today: Decimal
    net_collections_today: Decimal
    transactions_count_today: int
    date_basis: Literal["transaction_occurred_at"] = "transaction_occurred_at"


class DashboardOverviewResponse(BaseModel):
    """Authoritative polling-friendly reception dashboard snapshot."""

    as_of: datetime
    hotel_date: date
    hotel_timezone: str
    total_rooms: int
    active_rooms: int
    inactive_rooms: int
    occupied_rooms: int
    reserved_not_occupied_rooms: int
    available_today_rooms: int
    cleaning_rooms: int
    maintenance_rooms: int
    display_precedence: str = (
        "occupied > reserved_not_occupied > maintenance > cleaning > ready_available"
    )
    expected_arrivals_today: int
    completed_check_ins_today: int
    expected_departures_today: int
    completed_check_outs_today: int
    in_house_guests_count: int
    overdue_departures_count: int
    physical_occupancy_numerator: int
    physical_occupancy_denominator: int
    physical_occupancy_percent: Decimal
    financial_summary: DashboardFinancialSummary | None = None


class DashboardRoomCard(BaseModel):
    room_id: uuid.UUID
    room_number: str
    room_type_id: uuid.UUID
    room_type_code: str
    room_type_name: str
    effective_capacity: int
    is_active: bool
    operational_state: OperationalState
    is_occupied: bool
    is_immediately_eligible: bool
    has_reservation_in_window: bool
    allocation_status: AllocationStatus | None = None
    active_stay_id: uuid.UUID | None = None
    booking_reference: str | None = None
    current_guest_name: str | None = None
    planned_check_out_date: date | None = None
    is_overdue: bool = False


class DashboardFloorSummary(BaseModel):
    floor_id: uuid.UUID
    floor_number: int
    name: str
    display_order: int
    is_active: bool
    total_rooms: int
    active_rooms: int
    occupied_rooms: int
    cleaning_rooms: int
    maintenance_rooms: int
    ready_unoccupied_rooms: int
    rooms: list[DashboardRoomCard]


class DashboardFloorsResponse(BaseModel):
    as_of: datetime
    hotel_date: date
    hotel_timezone: str
    floors: list[DashboardFloorSummary]


class DashboardOccupancyResponse(BaseModel):
    snapshot: OperationsOccupancyResponse
    physical_occupancy_numerator: int
    active_inventory_denominator: int
    physical_occupancy_percent_of_active: Decimal
    ready_inventory_denominator: int
    physical_occupancy_percent_of_ready: Decimal
    denominator_note: str = (
        "Active inventory counts all is_active rooms; ready denominator excludes "
        "cleaning and maintenance rooms."
    )


def _default_search_entities() -> list[Literal["guests", "reservations", "stays", "rooms"]]:
    return ["guests", "reservations", "stays", "rooms"]


class GlobalSearchRequest(BaseModel):
    """Body-based unified search preventing sensitive terms from appearing in URLs/logs."""

    query: str = Field(min_length=1, max_length=120)
    entities: list[Literal["guests", "reservations", "stays", "rooms"]] = Field(
        default_factory=_default_search_entities
    )
    include_archived_guests: bool = False
    limit_per_entity: int = Field(default=10, ge=1, le=25)

    @field_validator("query")
    @classmethod
    def check_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Search text cannot be blank.")
        return value


class GlobalSearchResultItem(BaseModel):
    entity_type: Literal["guest", "reservation", "stay", "room"]
    entity_id: uuid.UUID
    title: str
    subtitle: str
    status: str | None = None


class GlobalSearchResponse(BaseModel):
    permitted_entities: list[str]
    items: list[GlobalSearchResultItem]


class ReservationStaySearchRequest(BaseModel):
    """Centralized body-based reservation & stay search (no join duplicates)."""

    booking_reference: str | None = Field(default=None, max_length=40)
    reservation_id: uuid.UUID | None = None
    stay_id: uuid.UUID | None = None
    guest_name: str | None = Field(default=None, max_length=120)
    room_number: str | None = Field(default=None, max_length=32)
    source: BookingSource | None = None
    booking_status: BookingStatus | None = None
    stay_status: StayStatus | None = None
    arrival_from: date | None = None
    arrival_to: date | None = None
    departure_from: date | None = None
    departure_to: date | None = None
    sort_by: Literal["created_at", "check_in_date", "check_out_date", "booking_reference"] = (
        "created_at"
    )
    sort_dir: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "ReservationStaySearchRequest":
        if self.arrival_from and self.arrival_to and self.arrival_to < self.arrival_from:
            raise ValueError("arrival_to must be on or after arrival_from.")
        if self.departure_from and self.departure_to and self.departure_to < self.departure_from:
            raise ValueError("departure_to must be on or after departure_from.")
        return self


class ReservationStaySearchItem(BaseModel):
    booking_id: uuid.UUID
    booking_reference: str
    booking_status: BookingStatus
    source: BookingSource
    stay_id: uuid.UUID | None
    stay_status: StayStatus | None
    primary_guest_id: uuid.UUID
    primary_guest_name: str
    room_numbers: list[str]
    check_in_date: date
    check_out_date: date
    guest_count: int
    created_at: datetime


class ReservationStaySearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ReservationStaySearchItem]


DashboardAvailabilityPayload = AvailabilitySummaryResponse
