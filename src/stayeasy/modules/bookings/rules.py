"""Pure booking & stay lifecycle rules (no DB dependency for direct unit testing)."""

from datetime import date
from decimal import Decimal

from stayeasy.core.constants import BookingStatus
from stayeasy.core.exceptions import ConflictError
from stayeasy.core.money import quantize_money
from stayeasy.core.time import nights_between

ALLOWED_BOOKING_TRANSITIONS: dict[BookingStatus, frozenset[BookingStatus]] = {
    BookingStatus.PENDING: frozenset(
        {BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN, BookingStatus.CANCELLED}
    ),
    BookingStatus.CONFIRMED: frozenset(
        {BookingStatus.CHECKED_IN, BookingStatus.CANCELLED, BookingStatus.NO_SHOW}
    ),
    BookingStatus.CHECKED_IN: frozenset({BookingStatus.CHECKED_OUT}),
    BookingStatus.CHECKED_OUT: frozenset(),
    BookingStatus.CANCELLED: frozenset(),
    BookingStatus.NO_SHOW: frozenset(),
}


def ensure_booking_transition(current: BookingStatus, target: BookingStatus) -> None:
    """Validate booking status transitions and raise ConflictError when invalid."""
    allowed = ALLOWED_BOOKING_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ConflictError(
            f"Cannot transition booking from '{current.value}' to '{target.value}'.",
            code="invalid_booking_transition",
        )


def compute_expected_stay_amount(
    *,
    nightly_rate: Decimal,
    check_in_date: date,
    check_out_date: date,
) -> Decimal:
    """Compute exact expected stay charge from rate snapshot and night count."""
    nights = nights_between(check_in_date, check_out_date)
    return quantize_money(nightly_rate * Decimal(nights))
