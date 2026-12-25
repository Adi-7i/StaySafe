"""Schemas for date-range availability and dashboard summaries."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from stayeasy.core.constants import OperationalState


class AvailableRoomItem(BaseModel):
    room_id: uuid.UUID
    room_number: str
    floor_id: uuid.UUID
    floor_number: int
    room_type_id: uuid.UUID
    room_type_code: str
    room_type_name: str
    effective_capacity: int
    effective_base_rate: Decimal
    operational_state: OperationalState
    is_date_available: bool


class AvailabilityResponse(BaseModel):
    check_in_date: date
    check_out_date: date
    total_active_rooms: int
    available_count: int
    rooms: list[AvailableRoomItem]


class DashboardSummaryResponse(BaseModel):
    as_of: datetime
    hotel_date: date
    total_rooms: int
    active_rooms: int
    inactive_rooms: int
    # Operational state counts (distinct from reservation availability)
    operational_ready: int
    operational_cleaning: int
    operational_maintenance: int
    # Date-based reservation/stay counts for hotel_date
    occupied_tonight: int
    reserved_arrivals_today: int
    expected_departures_today: int
    unallocated_ready_rooms: int
