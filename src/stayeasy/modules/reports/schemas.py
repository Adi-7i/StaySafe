"""Schemas for daily reports, pending balances, and occupancy summaries."""

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from stayeasy.core.constants import BookingStatus, PaymentMethod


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
    report_date: date
    timezone: str
    check_ins_count: int
    check_outs_count: int
    total_collected: Decimal
    total_refunded: Decimal
    net_collections: Decimal
    collections_by_method: list[CollectionsByMethod]


class PendingBalancesReportResponse(BaseModel):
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
