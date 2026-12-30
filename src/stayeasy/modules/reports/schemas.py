"""Schemas for daily reports, pending balances, and occupancy summaries."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from stayeasy.core.constants import (
    BookingSource,
    BookingStatus,
    DerivedPaymentStatus,
    PaymentMethod,
    PaymentType,
    StayStatus,
)


class CollectionsByMethod(BaseModel):
    method: PaymentMethod
    collected: Decimal
    refunded: Decimal
    net: Decimal


class PendingBalanceItem(BaseModel):
    booking_id: uuid.UUID
    booking_reference: str
    status: BookingStatus
    check_in_date: date
    check_out_date: date
    expected_amount: Decimal
    net_paid: Decimal
    outstanding_balance: Decimal


class DailyReportResponse(BaseModel):
    currency_code: str
    report_date: date
    timezone: str
    check_ins_count: int
    check_outs_count: int
    total_collected: Decimal
    total_refunded: Decimal
    net_collections: Decimal
    collections_by_method: list[CollectionsByMethod]


class PendingBalancesReportResponse(BaseModel):
    currency_code: str
    total_outstanding: Decimal
    bookings_count: int
    items: list[PendingBalanceItem]


class OccupancySummaryResponse(BaseModel):
    from_date: date
    to_date: date
    active_rooms: int
    total_room_nights_available: int
    total_room_nights_booked: int
    occupancy_rate_percent: Decimal
    bookings_by_status: dict[str, int]


class CheckInReportItem(BaseModel):
    stay_id: uuid.UUID
    booking_id: uuid.UUID
    booking_reference: str
    guest_name: str
    room_number: str | None
    planned_arrival_date: date
    actual_check_in_at: datetime
    guest_count: int
    source: BookingSource
    checked_in_by_id: uuid.UUID | None


class CheckInReportResponse(BaseModel):
    from_date: date
    to_date: date
    timezone: str
    total: int
    limit: int
    offset: int
    items: list[CheckInReportItem]


class CheckOutReportItem(BaseModel):
    stay_id: uuid.UUID
    booking_id: uuid.UUID
    booking_reference: str
    guest_name: str
    room_numbers: list[str]
    planned_departure_date: date
    actual_check_out_at: datetime
    checked_out_by_id: uuid.UUID | None
    outstanding_balance: Decimal | None = None
    payment_status: DerivedPaymentStatus | None = None


class CheckOutReportResponse(BaseModel):
    from_date: date
    to_date: date
    timezone: str
    financial_fields_included: bool
    balance_basis: Literal["current_live_balance"] | None = None
    total: int
    limit: int
    offset: int
    items: list[CheckOutReportItem]


class CollectionMethodBreakdown(BaseModel):
    method: PaymentMethod
    gross_receipts: Decimal
    completed_refunds: Decimal
    payment_reversals: Decimal
    net_collections: Decimal
    transaction_count: int


class CollectionTransactionItem(BaseModel):
    id: uuid.UUID
    receipt_reference: str
    booking_id: uuid.UUID
    booking_reference: str
    payment_type: PaymentType
    method: PaymentMethod
    amount: Decimal
    currency_code: str
    recorded_by_id: uuid.UUID | None
    occurred_at: datetime


class CollectionsReportResponse(BaseModel):
    """Authoritative collections report (NOT recognized revenue or bank settlement)."""

    as_of: datetime
    from_date: date
    to_date: date
    timezone: str
    currency_code: str
    date_basis: Literal["transaction_occurred_at"] = "transaction_occurred_at"
    gross_receipts: Decimal
    cash_receipts: Decimal
    upi_receipts: Decimal
    card_receipts: Decimal
    completed_refunds: Decimal
    payment_reversals: Decimal
    net_recorded_collections: Decimal
    transaction_count: int
    by_method: list[CollectionMethodBreakdown]
    total_transactions: int
    limit: int
    offset: int
    transactions: list[CollectionTransactionItem]


class OutstandingBalanceReportItem(BaseModel):
    booking_id: uuid.UUID
    booking_reference: str
    stay_id: uuid.UUID | None
    guest_name: str
    booking_status: BookingStatus
    stay_status: StayStatus | None
    check_in_date: date
    check_out_date: date
    currency_code: str
    gross_amount: Decimal
    total_discounts: Decimal
    total_charge_adjustments: Decimal
    net_payable: Decimal
    net_received: Decimal
    outstanding_balance: Decimal
    payment_status: DerivedPaymentStatus


class OutstandingBalanceReportResponse(BaseModel):
    as_of: datetime
    scope: Literal["all", "active_stays", "future_reservations", "completed_stays"]
    balance_basis: Literal["current_live_balance"] = "current_live_balance"
    currency_code: str
    total_outstanding: Decimal
    total_overpaid_credit: Decimal
    total: int
    limit: int
    offset: int
    items: list[OutstandingBalanceReportItem]


class ReservationSummaryReportResponse(BaseModel):
    as_of: datetime
    from_date: date
    to_date: date
    timezone: str
    created_in_period_count: int
    scheduled_arrivals_in_period_count: int
    confirmed_count: int
    cancelled_count: int
    walk_in_count: int
    advance_count: int
    no_show_count: int
    by_source: dict[str, int]
    by_status: dict[str, int]
    by_room_type: dict[str, int]
