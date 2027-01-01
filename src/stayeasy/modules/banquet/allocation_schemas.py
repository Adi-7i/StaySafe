"""Public scheduling contracts and the reservation service input."""

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, JsonValue, field_validator, model_validator

from stayeasy.core.constants import ClimateType
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.modules.banquet.allocation_models import AllocationCategory
from stayeasy.modules.banquet.scheduling import (
    BufferMinutes,
    OffsetTimestamp,
    build_schedule,
    validate_query_window,
)
from stayeasy.modules.banquet.schemas import (
    Capacity,
    ConfigurationPatch,
    Description,
    Label,
    Location,
    Reason,
    RequestModel,
)


class ScheduleRequest(RequestModel):
    start_at: OffsetTimestamp
    end_at: OffsetTimestamp

    @field_validator("start_at", "end_at")
    @classmethod
    def to_utc(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Timestamp is outside the supported UTC range.") from exc


class ReservationSchedule(ScheduleRequest):
    hall_id: uuid.UUID
    guest_count: Capacity
    layout_id: uuid.UUID | None = None
    setup_minutes: BufferMinutes = 0
    cleanup_minutes: BufferMinutes = 0

    @model_validator(mode="after")
    def validate_schedule(self) -> Self:
        build_schedule(self.start_at, self.end_at, self.setup_minutes, self.cleanup_minutes)
        return self


class AvailabilityQuery(PageParams, ScheduleRequest):
    hall_id: uuid.UUID | None = None
    location: Location | None = None
    climate_type: ClimateType | None = None
    guest_count: Capacity | None = None
    layout_name: Label | None = None
    setup_minutes: BufferMinutes = 0
    cleanup_minutes: BufferMinutes = 0
    include_uncertain: bool = False

    @field_validator("guest_count", mode="before")
    @classmethod
    def parse_query_capacity(cls, value: object) -> object:
        # Query parameters arrive as text. Reservation body capacity remains a strict integer.
        if (
            isinstance(value, str)
            and 0 < len(value) <= 10
            and value.isascii()
            and value.isdecimal()
        ):
            return int(value)
        return value

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        window = build_schedule(
            self.start_at, self.end_at, self.setup_minutes, self.cleanup_minutes
        )
        validate_query_window(window)
        return self


class AllocationQuery(PageParams, ScheduleRequest):
    include_released: bool = False

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        validate_query_window(build_schedule(self.start_at, self.end_at))
        return self


class MaintenanceCreate(ScheduleRequest):
    reason: Reason
    note: Description | None = None

    @model_validator(mode="after")
    def validate_schedule(self) -> Self:
        build_schedule(self.start_at, self.end_at)
        return self


class MaintenancePatch(ConfigurationPatch):
    nullable_fields = frozenset({"note"})

    start_at: OffsetTimestamp | None = None
    end_at: OffsetTimestamp | None = None
    maintenance_reason: Reason | None = None
    note: Description | None = None

    @field_validator("start_at", "end_at")
    @classmethod
    def to_utc(cls, value: datetime | None) -> datetime | None:
        return ScheduleRequest.to_utc(value) if value is not None else None


class Eligibility(StrEnum):
    AVAILABLE = "available"
    MAINTENANCE_END_UNKNOWN = "maintenance_end_unknown"


class AvailableHall(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    location: str
    max_capacity: int
    climate_type: ClimateType
    layout_id: uuid.UUID | None
    layout_name: str | None
    layout_capacity: int | None
    eligibility: Eligibility


class AvailabilityResponse(PageResponse[AvailableHall]):
    hotel_timezone: str
    effective_start: datetime
    effective_end: datetime


class AllocationSummary(BaseModel):
    id: uuid.UUID
    hall_id: uuid.UUID
    category: AllocationCategory
    start_at: datetime
    end_at: datetime
    setup_minutes: int
    cleanup_minutes: int
    effective_start: datetime
    effective_end: datetime
    is_blocking: bool


class MaintenanceResponse(AllocationSummary):
    reason: str
    note: str | None
    created_at: datetime
    updated_at: datetime
    created_by_id: uuid.UUID
    updated_by_id: uuid.UUID
    released_at: datetime | None
    released_by_id: uuid.UUID | None
    release_reason: str | None


class AllocationHistoryEntry(BaseModel):
    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    occurred_at: datetime
    correlation_id: str | None
    reason: str | None
    old_values: dict[str, JsonValue] | None
    new_values: dict[str, JsonValue]
