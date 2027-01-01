"""Typed banquet customer, booking and lifecycle contracts."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

from stayeasy.core.pagination import PageParams
from stayeasy.modules.banquet.allocation_schemas import ReservationSchedule, ScheduleRequest
from stayeasy.modules.banquet.booking_models import BookingState, CustomerKind
from stayeasy.modules.banquet.financial_schemas import (
    AdditionalChargeRequest,
    ChargeAdjustmentRequest,
    Settlement,
)
from stayeasy.modules.banquet.models import ChargingBasis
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
    ReasonRequest,
    RequestModel,
)
from stayeasy.modules.guests.rules import normalize_email_address, normalize_phone_number

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Phone = Annotated[str, StringConstraints(max_length=32)]
Email = Annotated[str, StringConstraints(max_length=255)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Source = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")]


class Contact(RequestModel):
    name: Name
    phone: Phone
    email: Email | None = None

    @field_validator("phone")
    @classmethod
    def phone_required(cls, value: str) -> str:
        if "+" in value.strip()[1:]:
            raise ValueError("Use a plus sign only at the start of a telephone number.")
        phone = normalize_phone_number(value)
        if phone is None:
            raise ValueError("A contact phone number is required.")
        return phone

    @field_validator("email")
    @classmethod
    def email_normalized(cls, value: str | None) -> str | None:
        return normalize_email_address(value)


class CustomerCreate(RequestModel):
    kind: CustomerKind
    organization_name: Name | None = None
    guest_id: uuid.UUID | None = None
    primary: Contact | None = None
    address: Address | None = None
    alternate: Contact | None = None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if self.kind == CustomerKind.ORGANIZATION:
            if self.organization_name is None or self.guest_id is not None:
                raise ValueError("An organization needs its name and its own contact.")
        elif self.organization_name is not None:
            raise ValueError("An individual cannot have an organization name.")
        if self.guest_id is not None:
            if self.primary is not None or self.address is not None:
                raise ValueError("The linked guest provides the primary contact and address.")
        elif self.primary is None:
            raise ValueError("A primary contact is required.")
        return self


class CustomerPatch(ConfigurationPatch):
    nullable_fields = frozenset({"address", "alternate"})

    organization_name: Name | None = None
    primary: Contact | None = None
    address: Address | None = None
    alternate: Contact | None = None


class ContactFilters(PageParams, RequestModel):
    phone: Phone | None = None
    email: Email | None = None

    @field_validator("phone")
    @classmethod
    def phone_normalized(cls, value: str | None) -> str | None:
        return Contact.phone_required(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def exact_email(cls, value: str | None) -> str | None:
        return normalize_email_address(value)


class CustomerQuery(ContactFilters):
    name: Name | None = None
    kind: CustomerKind | None = None


class CustomerSummary(BaseModel):
    id: uuid.UUID
    kind: CustomerKind
    display_name: str
    guest_id: uuid.UUID | None


class ContactSnapshot(BaseModel):
    organization_name: str | None
    primary: Contact
    alternate: Contact | None


class CustomerDetail(CustomerSummary):
    contact: ContactSnapshot | None = None
    address: str | None = None


class BookingCreate(ReservationSchedule):
    customer_id: uuid.UUID
    event_type_id: uuid.UUID
    event_name: Name
    description: Description | None = None
    operational_notes: Description | None = None
    source: Source
    external_reference: Reference | None = None
    rate_id: uuid.UUID | None = None
    status: Literal[BookingState.PROVISIONAL, BookingState.CONFIRMED]

    @model_validator(mode="after")
    def confirmed_rate_required(self) -> Self:
        if self.status == BookingState.CONFIRMED and self.rate_id is None:
            raise ValueError("Select a hall rate for a confirmed booking.")
        return self


class BookingPatch(ConfigurationPatch):
    nullable_fields = frozenset({"description", "operational_notes", "layout_id", "rate_id"})

    customer_id: uuid.UUID | None = None
    event_type_id: uuid.UUID | None = None
    event_name: Name | None = None
    description: Description | None = None
    operational_notes: Description | None = None
    guest_count: Capacity | None = None
    layout_id: uuid.UUID | None = None
    rate_id: uuid.UUID | None = None


class ConfirmRequest(RequestModel):
    rate_id: uuid.UUID | None = None


class RescheduleRequest(ScheduleRequest, ReasonRequest):
    financial_change: AdditionalChargeRequest | ChargeAdjustmentRequest | None = None
    setup_minutes: BufferMinutes | None = None
    cleanup_minutes: BufferMinutes | None = None

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        build_schedule(
            self.start_at, self.end_at, self.setup_minutes or 0, self.cleanup_minutes or 0
        )
        return self


class ChangeHallRequest(ReasonRequest):
    financial_change: AdditionalChargeRequest | ChargeAdjustmentRequest | None = None
    hall_id: uuid.UUID
    layout_id: uuid.UUID | None
    rate_id: uuid.UUID | None = None
    retain_agreed_rate: bool = False

    @model_validator(mode="after")
    def one_rate_choice(self) -> Self:
        if self.rate_id is not None and self.retain_agreed_rate:
            raise ValueError("Select a destination rate or explicitly keep the agreed rate.")
        return self


class ExtendRequest(ReasonRequest):
    financial_change: AdditionalChargeRequest | ChargeAdjustmentRequest | None = None
    end_at: OffsetTimestamp

    @field_validator("end_at")
    @classmethod
    def to_utc(cls, value: datetime) -> datetime:
        return ScheduleRequest.to_utc(value)


class BookingQuery(ContactFilters):
    # Booking filters operate on the booked contact snapshot, independent of current profile edits.
    reference: Reference | None = None
    event_name: Name | None = None
    customer_name: Name | None = None
    hall_id: uuid.UUID | None = None
    event_type_id: uuid.UUID | None = None
    status: BookingState | None = None
    source: Source | None = None
    start_at: OffsetTimestamp | None = None
    end_at: OffsetTimestamp | None = None
    upcoming: bool = False

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        if (self.start_at is None) != (self.end_at is None):
            raise ValueError("Supply both start_at and end_at for a booking range.")
        if self.start_at is not None and self.end_at is not None:
            validate_query_window(build_schedule(self.start_at, self.end_at))
        return self


class BookingSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference: str
    source: str
    event_name: str
    customer_id: uuid.UUID
    event_type_id: uuid.UUID
    hall_id: uuid.UUID
    layout_id: uuid.UUID | None
    allocation_id: uuid.UUID | None
    status: BookingState
    guest_count: int
    start_at: datetime
    end_at: datetime
    setup_minutes: int
    cleanup_minutes: int
    actual_start_at: datetime | None
    actual_end_at: datetime | None
    cleanup_until: datetime | None
    cleanup_conflicts: int | None


class BookingDetail(BookingSummary):
    hotel_id: uuid.UUID
    description: str | None
    operational_notes: str | None
    external_reference: str | None
    rate_id: uuid.UUID | None
    agreed_basis: ChargingBasis | None
    agreed_rate: Decimal | None
    currency_code: str | None
    rate_effective_from: datetime | None
    agreed_at: datetime | None
    agreed_by_id: uuid.UUID | None
    confirmed_at: datetime | None
    confirmed_by_id: uuid.UUID | None
    started_by_id: uuid.UUID | None
    completed_by_id: uuid.UUID | None
    cancelled_at: datetime | None
    cancelled_by_id: uuid.UUID | None
    cancellation_reason: str | None
    created_at: datetime
    updated_at: datetime
    created_by_id: uuid.UUID
    updated_by_id: uuid.UUID
    financial_settlement: Settlement = "unknown"


class BookingHistoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    occurred_at: datetime
    correlation_id: str | None
    old_values: dict[str, JsonValue] | None
    new_values: dict[str, JsonValue] | None
