"""Domain enumerations shared across StayEasy Phase 01 modules."""

from enum import StrEnum


class StaffRole(StrEnum):
    """Built-in staff roles (detailed permission matrix pending confirmation)."""

    RECEPTIONIST = "receptionist"
    MANAGER = "manager"
    ADMIN = "admin"


class OperationalState(StrEnum):
    """Room operational state, kept strictly distinct from booking availability."""

    READY = "ready"
    CLEANING = "cleaning"
    MAINTENANCE = "maintenance"


class ClimateType(StrEnum):
    """Authoritative AC / non-AC classification configured on room types."""

    AC = "ac"
    NON_AC = "non_ac"


class GuestIdType(StrEnum):
    """Supported guest identification document types."""

    AADHAAR = "aadhaar"
    PASSPORT = "passport"
    NATIONAL_ID = "national_id"
    DRIVING_LICENSE = "driving_license"
    VOTER_ID = "voter_id"
    OTHER = "other"


class IdVerificationStatus(StrEnum):
    """Verification state for a guest identification reference."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    REJECTED = "rejected"


class BookingSource(StrEnum):
    """How a reservation originated."""

    ADVANCE = "advance"
    DIRECT = "direct"
    PHONE = "phone"
    WALK_IN = "walk_in"
    OTHER = "other"


class BookingStatus(StrEnum):
    """Lifecycle states of a reservation/booking record."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class AllocationStatus(StrEnum):
    """Lifecycle states of a room allocation bound to a date interval."""

    RESERVED = "reserved"
    OCCUPIED = "occupied"
    RELEASED = "released"
    CANCELLED = "cancelled"


class StayStatus(StrEnum):
    """Lifecycle states of an actual physical guest stay."""

    ACTIVE = "active"
    COMPLETED = "completed"


class StayAssignmentStatus(StrEnum):
    """Lifecycle states of a physical room assignment within a stay."""

    ACTIVE = "active"
    TRANSFERRED = "transferred"
    ENDED = "ended"


class PaymentType(StrEnum):
    """Ledger entry direction/kind for payments."""

    PAYMENT = "payment"
    REFUND = "refund"
    REVERSAL = "reversal"


class PaymentMethod(StrEnum):
    """Recorded payment methods (no external payment gateway in Phase 01)."""

    CASH = "cash"
    UPI = "upi"
    CARD = "card"


class PaymentStatus(StrEnum):
    """Payment record status (ledger entries are immutable)."""

    RECORDED = "recorded"


class PaymentRecordSource(StrEnum):
    """Provenance of a recorded payment (no external gateway verification in Phase 09)."""

    MANUAL_RECORD = "manual_record"


class AdjustmentType(StrEnum):
    """Kinds of immutable financial adjustments separate from received payments."""

    DISCOUNT = "discount"
    CHARGE_ADJUSTMENT = "charge_adjustment"


class DerivedPaymentStatus(StrEnum):
    """Payment status derived strictly from authoritative ledger totals."""

    UNPAID = "unpaid"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    OVERPAID = "overpaid"


ACTIVE_ALLOCATION_STATUSES: frozenset[AllocationStatus] = frozenset(
    {AllocationStatus.RESERVED, AllocationStatus.OCCUPIED}
)

ACTIVE_BOOKING_STATUSES: frozenset[BookingStatus] = frozenset(
    {BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN}
)
