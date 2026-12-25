"""Pydantic schemas for hotel profile, floors, room types, and rooms."""

import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stayeasy.core.constants import OperationalState
from stayeasy.core.money import MoneyDecimal


class HotelUpsert(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    code: str = Field(min_length=2, max_length=32)
    timezone: str = "UTC"
    currency_code: str = Field(default="INR", min_length=3, max_length=3)
    address: str | None = Field(default=None, max_length=1000)
    contact_phone: str | None = Field(default=None, max_length=32)
    contact_email: str | None = Field(default=None, max_length=255)
    default_check_in_time: str | None = Field(default=None, max_length=10)
    default_check_out_time: str | None = Field(default=None, max_length=10)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {value!r}") from exc
        return value

    @field_validator("currency_code")
    @classmethod
    def check_currency_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha() or not cleaned.isascii():
            raise ValueError("currency_code must be a 3-letter ISO 4217 code.")
        return cleaned


class HotelResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    code: str
    timezone: str
    currency_code: str
    address: str | None
    contact_phone: str | None
    contact_email: str | None
    default_check_in_time: str | None
    default_check_out_time: str | None
    created_at: datetime
    updated_at: datetime


class FloorCreate(BaseModel):
    floor_number: int = Field(ge=-5, le=200)
    name: str = Field(min_length=1, max_length=80)


class FloorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    is_active: bool | None = None


class FloorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    floor_number: int
    name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RoomTypeCreate(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    max_occupancy: int = Field(ge=1, le=20)
    base_rate: MoneyDecimal = Field(ge=Decimal("0.00"))


class RoomTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    max_occupancy: int | None = Field(default=None, ge=1, le=20)
    base_rate: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    is_active: bool | None = None


class RoomTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    description: str | None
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


class RoomUpdate(BaseModel):
    floor_id: uuid.UUID | None = None
    room_type_id: uuid.UUID | None = None
    capacity_override: int | None = Field(default=None, ge=1, le=20)
    base_rate_override: MoneyDecimal | None = Field(default=None, ge=Decimal("0.00"))
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=1000)


class RoomStateUpdate(BaseModel):
    operational_state: OperationalState
    notes: str | None = Field(default=None, max_length=1000)


class RoomResponse(BaseModel):
    id: uuid.UUID
    room_number: str
    floor_id: uuid.UUID
    floor_number: int
    floor_name: str
    room_type_id: uuid.UUID
    room_type_code: str
    room_type_name: str
    effective_capacity: int
    effective_base_rate: Decimal
    is_active: bool
    operational_state: OperationalState
    notes: str | None
    created_at: datetime
    updated_at: datetime
