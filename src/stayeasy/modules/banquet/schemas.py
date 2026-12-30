"""Banquet configuration request and response contracts."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from stayeasy.core.constants import ClimateType
from stayeasy.core.money import ExactMoneyDecimal
from stayeasy.core.pagination import PageParams
from stayeasy.modules.banquet.models import ChargingBasis, HallCondition


def upper_trim(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


def unique_facilities(values: list[str]) -> list[str]:
    if len({value.casefold() for value in values}) != len(values):
        raise ValueError("Facilities must be unique.")
    return values


Code = Annotated[
    str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,31}$"), BeforeValidator(upper_trim)
]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$"), BeforeValidator(upper_trim)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Location = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Capacity = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
FloorArea = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2, allow_inf_nan=False)]
RateAmount = Annotated[ExactMoneyDecimal, Field(ge=0)]
Facilities = Annotated[list[Label], Field(max_length=24), AfterValidator(unique_facilities)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def reject_null_characters(cls, data: object) -> object:
        if isinstance(data, dict):
            for value in data.values():
                strings = value if isinstance(value, list) else [value]
                if any(isinstance(item, str) and "\x00" in item for item in strings):
                    raise ValueError("Text values cannot contain NUL characters.")
        return data


class ReasonRequest(RequestModel):
    reason: Reason


class ConfigurationPatch(ReasonRequest):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def reject_empty_patch(self) -> Self:
        fields = self.model_fields_set - {"reason"}
        if not fields:
            raise ValueError("Provide at least one configuration field.")
        for field in fields - self.nullable_fields:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        return self


class HallCreate(RequestModel):
    hotel_id: uuid.UUID | None = None
    code: Code
    name: Name
    description: Description | None = None
    location: Location
    floor_id: uuid.UUID | None = None
    max_capacity: Capacity
    floor_area_sqm: FloorArea | None = None
    climate_type: ClimateType
    classification: Label | None = None
    facilities: Facilities = Field(default_factory=list)
    operating_open_minute: Annotated[int, Field(strict=True, ge=0, lt=1440)] | None = None
    operating_duration_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)] | None = None


class HallPatch(ConfigurationPatch):
    nullable_fields = frozenset({"description", "floor_id", "floor_area_sqm", "classification"})

    code: Code | None = None
    name: Name | None = None
    description: Description | None = None
    location: Location | None = None
    floor_id: uuid.UUID | None = None
    max_capacity: Capacity | None = None
    floor_area_sqm: FloorArea | None = None
    climate_type: ClimateType | None = None
    classification: Label | None = None
    facilities: Facilities | None = None
    operating_open_minute: Annotated[int, Field(strict=True, ge=0, lt=1440)] | None = None
    operating_duration_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)] | None = None


class ConditionUpdate(ReasonRequest):
    operational_condition: HallCondition


class LayoutCreate(RequestModel):
    name: Label
    max_capacity: Capacity


class LayoutPatch(ConfigurationPatch):
    name: Label | None = None
    max_capacity: Capacity | None = None


class RateCreate(RequestModel):
    charging_basis: ChargingBasis
    amount: RateAmount
    currency_code: Currency | None = None
    is_active: bool = True


class RatePatch(ConfigurationPatch):
    amount: RateAmount | None = None
    currency_code: Currency | None = None
    is_active: bool | None = None


class EventTypeCreate(RequestModel):
    hotel_id: uuid.UUID | None = None
    code: Code
    name: Name
    description: Description | None = None


class EventTypePatch(ConfigurationPatch):
    nullable_fields = frozenset({"description"})

    code: Code | None = None
    name: Name | None = None
    description: Description | None = None
    is_active: bool | None = None


class HallFilters(PageParams, RequestModel):
    name: Name | None = None
    code: Code | None = None
    floor_id: uuid.UUID | None = None
    location: Location | None = None
    min_capacity: Annotated[int, Field(ge=1, le=2_147_483_647)] | None = None
    climate_type: ClimateType | None = None
    is_active: bool | None = None
    operational_condition: HallCondition | None = None
    charging_basis: ChargingBasis | None = None


class EventTypeFilters(PageParams, RequestModel):
    name: Name | None = None
    code: Code | None = None
    is_active: bool | None = None


class RateFilters(PageParams, RequestModel):
    charging_basis: ChargingBasis | None = None
    is_active: bool | None = None


class ConfigurationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    created_by_id: uuid.UUID
    updated_by_id: uuid.UUID


class HallResponse(ConfigurationResponse):
    hotel_id: uuid.UUID
    code: str
    name: str
    description: str | None
    location: str
    floor_id: uuid.UUID | None
    max_capacity: int
    floor_area_sqm: Decimal | None
    climate_type: ClimateType
    classification: str | None
    facilities: list[str]
    is_active: bool
    operational_condition: HallCondition
    operating_open_minute: int
    operating_duration_minutes: int
    operating_hours_since: datetime


class LayoutResponse(ConfigurationResponse):
    hall_id: uuid.UUID
    name: str
    max_capacity: int


class RateResponse(ConfigurationResponse):
    hall_id: uuid.UUID
    charging_basis: ChargingBasis
    amount: Decimal
    currency_code: str
    is_active: bool
    effective_from: datetime


class EventTypeResponse(ConfigurationResponse):
    hotel_id: uuid.UUID
    code: str
    name: str
    description: str | None
    is_active: bool


class HistoryResponse(BaseModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    hotel_id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    old_values: dict[str, JsonValue] | None
    new_values: dict[str, JsonValue]
    reason: str | None
    correlation_id: str | None
    occurred_at: datetime
