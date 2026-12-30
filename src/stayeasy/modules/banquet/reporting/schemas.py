"""Bounded request and response contracts for banquet reporting."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.modules.banquet.booking_models import BookingState
from stayeasy.modules.banquet.booking_schemas import BookingQuery, BookingSummary
from stayeasy.modules.banquet.financial_models import BanquetPaymentMethod, EntryKind
from stayeasy.modules.banquet.financial_schemas import Settlement
from stayeasy.modules.banquet.models import HallCondition
from stayeasy.modules.banquet.scheduling import (
    OffsetTimestamp,
    build_schedule,
    validate_query_window,
)
from stayeasy.modules.banquet.schemas import RequestModel

type LocalDate = date

PeriodKind = Literal["day", "week", "month", "custom"]
UpcomingKind = Literal[
    "today",
    "tomorrow",
    "range",
    "awaiting_confirmation",
    "starting_soon",
    "in_progress",
    "ending_soon",
    "overrunning",
    "maintenance",
]
NameFragment = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)
]
SafeOffset = Annotated[int, Field(ge=0, le=10000)]


class ReportPage(PageParams):
    offset: SafeOffset = 0


class PeriodQuery(RequestModel):
    period: PeriodKind = "day"
    date: LocalDate | None = None
    start_at: OffsetTimestamp | None = None
    end_at: OffsetTimestamp | None = None

    @model_validator(mode="after")
    def check_period(self) -> Self:
        if self.period == "custom":
            if self.start_at is None or self.end_at is None or self.date is not None:
                raise ValueError("Custom periods require start_at and end_at.")
            validate_query_window(build_schedule(self.start_at, self.end_at))
        elif self.start_at is not None or self.end_at is not None:
            raise ValueError("Use period=custom with explicit timestamps.")
        return self


class CalendarQuery(PeriodQuery, ReportPage):
    hall_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    status: list[BookingState] = Field(default_factory=list, max_length=5)
    include_completed: bool = False
    include_cancelled: bool = False
    include_customer: bool = False


class HallScheduleQuery(PeriodQuery, ReportPage):
    limit: int = Field(default=12, ge=1, le=20)
    hall_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class UpcomingQuery(CalendarQuery):
    view: UpcomingKind = "today"
    minutes: int | None = Field(default=None, ge=1, le=1440)

    @model_validator(mode="after")
    def check_horizon(self) -> Self:
        rolling = self.view in ("starting_soon", "ending_soon")
        if rolling != (self.minutes is not None):
            raise ValueError("Supply minutes only for starting_soon or ending_soon.")
        if self.view in ("today", "tomorrow", "starting_soon", "ending_soon") and (
            self.period != "day" or self.date is not None
        ):
            raise ValueError("This view uses a period relative to the current time.")
        return self


class SearchRequest(BookingQuery):
    offset: SafeOffset = 0
    reference_contains: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=41)] | None
    ) = None
    hall_name: NameFragment | None = None
    organization_name: NameFragment | None = None
    settlement: Settlement | None = None


class CustomerHistoryQuery(BookingQuery):
    offset: SafeOffset = 0
    include_financial: bool = False


class BalanceSummary(BaseModel):
    currency_code: str
    net_payable: Decimal | None
    net_received: Decimal
    outstanding_balance: Decimal | None
    customer_credit: Decimal | None
    settlement: Settlement
    due_date: date | None


class SearchResult(BookingSummary):
    hall_name: str
    event_type_name: str
    settlement: Settlement | None = None


class CustomerBookingItem(BookingSummary):
    financial: BalanceSummary | None = None


class Interval(BaseModel):
    start_at: datetime
    end_at: datetime


class ReportingPeriod(Interval):
    timezone: str
    as_of: datetime


class CustomerDisplay(BaseModel):
    id: uuid.UUID
    display_name: str


class CalendarEntry(BaseModel):
    id: uuid.UUID
    kind: Literal["event", "maintenance", "reservation"]
    booking_id: uuid.UUID | None
    allocation_id: uuid.UUID | None
    hall_id: uuid.UUID
    hall_name: str
    event_name: str | None
    event_type_id: uuid.UUID | None
    event_type_name: str | None
    status: BookingState | None
    planned: Interval
    setup: Interval | None
    cleanup: Interval | None
    effective_blocked: Interval | None
    setup_minutes: int
    cleanup_minutes: int
    actual_start_at: datetime | None
    actual_end_at: datetime | None
    actual_cleanup_until: datetime | None
    overrunning: bool
    guest_count: int | None
    customer: CustomerDisplay | None


class CalendarResponse(PageResponse[CalendarEntry]):
    period: ReportingPeriod


class HallCard(BaseModel):
    hall_id: uuid.UUID
    code: str
    name: str
    location: str
    capacity: int
    is_active: bool
    operational_condition: HallCondition


class HallSchedule(HallCard):
    scheduled_entries: list[CalendarEntry]
    entries_truncated: bool
    blocked_hours: Decimal
    blocked_intervals: list[Interval]
    unblocked_intervals: list[Interval]
    available_intervals: list[Interval] | None
    intervals_truncated: bool
    availability_basis: Literal["configured", "historical_schedule_unknown", "hall_not_ready"]


class HallScheduleResponse(PageResponse[HallSchedule]):
    period: ReportingPeriod


class UtilisationItem(HallCard):
    scheduled_event_hours: Decimal
    effective_event_hours: Decimal
    actual_completed_hours: Decimal
    maintenance_hours: Decimal
    scheduled_booking_count: int
    incomplete_actual_events: int
    average_clipped_event_hours: Decimal | None
    eligible_operating_hours: Decimal | None = None
    scheduled_utilisation_pct: Decimal | None = None
    effective_utilisation_pct: Decimal | None = None
    actual_utilisation_pct: Decimal | None = None


class UtilisationReport(PageResponse[UtilisationItem]):
    period: ReportingPeriod
    denominator: Literal["operating_hours_less_closures"] = "operating_hours_less_closures"


class OverviewQuery(PeriodQuery):
    hall_id: uuid.UUID | None = None


class BanquetOverview(BaseModel):
    period: ReportingPeriod
    hotel_date: date
    configured_halls: int
    active_halls: int
    inactive_halls: int
    maintenance_halls_now: int
    hosting_halls_now: int
    blocked_halls_now: int
    confirmed_starts_today: int
    provisional_bookings: int
    upcoming_events: int
    in_progress_events: int
    completed_today: int
    cancelled_in_period: int
    unblocked_ready_halls_in_period: int
    bookable_halls_in_period: int | None = None


class BookingReportQuery(OverviewQuery, ReportPage):
    date_axis: Literal["created", "scheduled", "confirmed", "started", "completed", "cancelled"] = (
        "scheduled"
    )
    group_by: Literal["hall", "event_type", "source", "status"] = "status"
    event_type_id: uuid.UUID | None = None
    status: BookingState | None = None
    source: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_-]{0,31}$")] | None = None
    customer_id: uuid.UUID | None = None


class BookingGroup(BaseModel):
    key: str
    label: str
    count: int


class BookingReport(PageResponse[BookingGroup]):
    period: ReportingPeriod
    date_axis: Literal["created", "scheduled", "confirmed", "started", "completed", "cancelled"]
    group_by: Literal["hall", "event_type", "source", "status"]
    bookings_count: int


class CollectionsQuery(OverviewQuery, ReportPage):
    booking_id: uuid.UUID | None = None
    payment_method: BanquetPaymentMethod | None = None
    staff_id: uuid.UUID | None = None


class CashTotals(BaseModel):
    currency_code: str
    gross_receipts: Decimal
    completed_refunds: Decimal
    payment_reversals: Decimal
    net_recorded_collections: Decimal
    transaction_count: int


class MethodTotals(CashTotals):
    method: BanquetPaymentMethod


class CollectionItem(BaseModel):
    id: uuid.UUID
    booking_id: uuid.UUID
    booking_reference: str
    hall_id: uuid.UUID
    kind: EntryKind
    amount: Decimal
    currency_code: str
    method: BanquetPaymentMethod
    receipt_reference: str | None
    original_receipt_reference: str | None
    recorded_by_id: uuid.UUID
    occurred_at: datetime


class CollectionsReport(PageResponse[CollectionItem]):
    period: ReportingPeriod
    totals: list[CashTotals]
    by_method: list[MethodTotals]


class OutstandingQuery(RequestModel, ReportPage):
    scope: Literal["all", "upcoming", "active", "completed", "cancelled"] = "all"
    hall_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    settlement: Settlement | None = None
    due_from: date | None = None
    due_to: date | None = None
    overdue_only: bool = False
    include_credits: bool = True
    include_unknown: bool = True

    @model_validator(mode="after")
    def check_due_dates(self) -> Self:
        if self.due_from is not None and self.due_to is not None and self.due_from > self.due_to:
            raise ValueError("due_from must be on or before due_to.")
        if self.settlement == "unknown" and (not self.include_unknown or self.overdue_only):
            raise ValueError("Unknown balances cannot be filtered as overdue or excluded.")
        if self.settlement == "overpaid" and not self.include_credits:
            raise ValueError("Overpaid settlement requires include_credits.")
        return self


class OutstandingItem(BalanceSummary):
    booking_id: uuid.UUID
    reference: str
    event_name: str
    hall_id: uuid.UUID
    hall_name: str
    customer: CustomerDisplay | None
    start_at: datetime
    status: BookingState
    overdue: bool | None


class BalanceTotals(BaseModel):
    currency_code: str
    known_outstanding: Decimal
    customer_credits: Decimal
    unknown_bookings: int


class OutstandingReport(PageResponse[OutstandingItem]):
    as_of: datetime
    timezone: str
    totals: list[BalanceTotals]


class PayableTotals(BalanceTotals):
    hall_charges: Decimal
    additional_charges: Decimal
    discounts: Decimal
    charge_adjustments: Decimal
    known_net_payable: Decimal
    unpaid_bookings: int
    partially_paid_bookings: int
    paid_bookings: int
    overpaid_bookings: int


class FinancialOverview(BaseModel):
    period: ReportingPeriod
    current_balances_for_planned_starts: list[PayableTotals]
    collections_by_transaction_time: list[CashTotals]
