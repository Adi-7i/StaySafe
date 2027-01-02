"""Pydantic schemas for property, floors, room types, rooms, history, and overview."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stayeasy.core.constants import ClimateType, OperationalState
from stayeasy.core.money import MoneyDecimal
from stayeasy.core.text import require_text


def _validate_tz(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, OSError) as exc:
        # Region folders such as "America" can surface as file errors.
        raise ValueError(f"Unknown IANA timezone: {value!r}") from exc
    return value


def _validate_currency(value: str) -> str:
    cleaned = value.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha() or not cleaned.isascii():
        raise ValueError("currency_code must be a 3-letter ISO 4217 code.")
    return cleaned


def _validate_optional_email(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
        raise ValueError("Invalid contact email format.")
    return cleaned


class HotelUpsert(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    code: str = Field(min_length=2, max_length=32)
    timezone: str = "UTC"
    currency_code: str = Field(default="INR", min_length=3, max_length=3)
    address: str | None = Field(default=None, max_length=1000)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=24)
    contact_phone: str | None = Field(default=None, max_length=32)
    contact_email: str | None = Field(default=None, max_length=255)
    default_check_in_time: str | None = Field(default=None, max_length=10)
    default_check_out_time: str | None = Field(default=None, max_length=10)

    @field_validator("name", "code")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        return _validate_tz(value)

    @field_validator("currency_code")
    @classmethod
    def check_currency_code(cls, value: str) -> str:
        return _validate_currency(value)

    @field_validator("contact_email")
    @classmethod
    def check_contact_email(cls, value: str | None) -> str | None:
        return _validate_optional_email(value)


class PropertyUpdate(BaseModel):
    """Partial update preserving singleton property identity."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    code: str | None = Field(default=None, min_length=2, max_length=32)
    timezone: str | None = None
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    address: str | None = Field(default=None, max_length=1000)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=24)
    contact_phone: str | None = Field(default=None, max_length=32)
    contact_email: str | None = Field(default=None, max_length=255)
    default_check_in_time: str | None = Field(default=None, max_length=10)
    default_check_out_time: str | None = Field(default=None, max_length=10)

    @field_validator("name", "code")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)

    @field_validator("name", "code", "timezone", "currency_code")
    @classmethod
    def reject_null(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str | None) -> str | None:
        return None if value is None else _validate_tz(value)

    @field_validator("currency_code")
    @classmethod
    def check_currency_code(cls, value: str | None) -> str | None:
        return None if value is None else _validate_currency(value)

    @field_validator("contact_email")
    @classmethod
    def check_contact_email(cls, value: str | None) -> str | None:
        return _validate_optional_email(value)


class HotelResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    code: str
    timezone: str
    currency_code: str
    address: str | None
    city: str | None
    state: str | None
    country: str | None
    postal_code: str | None
    contact_phone: str | None
    contact_email: str | None
    default_check_in_time: str | None
    default_check_out_time: str | None
    created_at: datetime
    updated_at: datetime


class FloorCreate(BaseModel):
    floor_number: int = Field(ge=-10, le=200)
    name: str = Field(min_length=1, max_length=80)
    display_order: int = Field(default=0, ge=-100, le=1000)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class FloorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    display_order: int | None = Field(default=None, ge=-100, le=1000)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class FloorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    hotel_id: uuid.UUID
    floor_number: int
    name: str
    display_order: int
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RoomTypeCreate(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    climate_type: ClimateType = ClimateType.NON_AC
    max_occupancy: int = Field(ge=1, le=20)
    base_rate: MoneyDecimal = Field(ge=Decimal("0.00"))

    @field_validator("code", "name")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class RoomTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    climate_type: ClimateType | None = None
    max_occupancy: int | None = Field(default=None, ge=1, le=20)
    base_rate: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class RoomTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    hotel_id: uuid.UUID
    code: str
    name: str
    description: str | None
    climate_type: ClimateType
    max_occupancy: int
    base_rate: Decimal
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RoomCreate(BaseModel):
    room_number: str = Field(min_length=1, max_length=32)
    floor_id: uuid.UUID
    room_type_id: uuid.UUID
    capacity_override: int | None = Field(default=None, ge=1, le=20)
    base_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    operational_state: OperationalState = OperationalState.READY
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("room_number")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class RoomUpdate(BaseModel):
    room_number: str | None = Field(default=None, min_length=1, max_length=32)
    floor_id: uuid.UUID | None = None
    room_type_id: uuid.UUID | None = None
    capacity_override: int | None = Field(default=None, ge=1, le=20)
    base_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("room_number")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class RoomLifecycleRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class RoomStateUpdate(BaseModel):
    operational_state: OperationalState
    reason: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)


class RoomResponse(BaseModel):
    id: uuid.UUID
    hotel_id: uuid.UUID
    room_number: str
    floor_id: uuid.UUID
    floor_number: int
    floor_name: str
    room_type_id: uuid.UUID
    room_type_code: str
    room_type_name: str
    climate_type: ClimateType
    effective_capacity: int
    effective_base_rate: Decimal
    rate_source: str
    is_active: bool
    operational_state: OperationalState
    notes: str | None
    deactivated_at: datetime | None
    deactivation_reason: str | None
    created_at: datetime
    updated_at: datetime


class RoomHistoryEntry(BaseModel):
    id: uuid.UUID
    entry_type: Literal["operational_condition", "configuration"]
    action: str
    actor_id: uuid.UUID | None
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    reason: str | None
    correlation_id: str | None
    occurred_at: datetime


class RoomTypeBreakdownItem(BaseModel):
    room_type_id: uuid.UUID
    code: str
    name: str
    climate_type: ClimateType
    total_rooms: int
    active_rooms: int


class FloorOverviewItem(BaseModel):
    floor_id: uuid.UUID
    floor_number: int
    name: str
    display_order: int
    is_active: bool
    total_rooms: int
    active_rooms: int
    inactive_rooms: int
    operational_ready: int
    operational_cleaning: int
    operational_maintenance: int
    rooms: list[RoomResponse]


class FloorWiseRoomOverviewResponse(BaseModel):
    """Inventory & operational condition overview (no fabricated reservation availability)."""

    total_rooms: int
    active_rooms: int
    inactive_rooms: int
    operational_ready: int
    operational_cleaning: int
    operational_maintenance: int
    room_type_breakdown: list[RoomTypeBreakdownItem]
    floors: list[FloorOverviewItem]
