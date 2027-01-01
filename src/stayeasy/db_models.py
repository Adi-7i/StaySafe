"""Central import of all ORM models so Base.metadata is fully populated for Alembic."""

from stayeasy.core.database import Base
from stayeasy.modules.accounts.models import (
    AdminBootstrapState,
    LoginAttempt,
    PermissionRecord,
    Role,
    RolePermission,
    StaffPermissionOverride,
    StaffRoleAssignment,
    StaffSession,
    StaffUser,
)
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet.allocation_models import BanquetAllocation, BanquetReservation
from stayeasy.modules.banquet.booking_models import BanquetBooking, BanquetCustomer
from stayeasy.modules.banquet.financial_models import BanquetFinancialAccount, BanquetFinancialEntry
from stayeasy.modules.banquet.models import (
    BanquetHall,
    BanquetHallLayout,
    BanquetHallRate,
    EventType,
)
from stayeasy.modules.bookings.models import (
    Booking,
    BookingOccupant,
    RoomAllocation,
    Stay,
    StayRoomAssignment,
)
from stayeasy.modules.guests.models import Guest, GuestIdentificationReference
from stayeasy.modules.hotel.models import (
    Floor,
    Hotel,
    Room,
    RoomOperationalConditionHistory,
    RoomType,
)
from stayeasy.modules.payments.models import FinancialAdjustment, IdempotencyRecord, Payment

__all__ = [
    "AdminBootstrapState",
    "AuditLog",
    "BanquetAllocation",
    "BanquetBooking",
    "BanquetCustomer",
    "BanquetFinancialAccount",
    "BanquetFinancialEntry",
    "BanquetHall",
    "BanquetHallLayout",
    "BanquetHallRate",
    "BanquetReservation",
    "Base",
    "Booking",
    "BookingOccupant",
    "EventType",
    "FinancialAdjustment",
    "Floor",
    "Guest",
    "GuestIdentificationReference",
    "Hotel",
    "IdempotencyRecord",
    "LoginAttempt",
    "Payment",
    "PermissionRecord",
    "Role",
    "RolePermission",
    "Room",
    "RoomAllocation",
    "RoomOperationalConditionHistory",
    "RoomType",
    "StaffPermissionOverride",
    "StaffRoleAssignment",
    "StaffSession",
    "StaffUser",
    "Stay",
    "StayRoomAssignment",
]
