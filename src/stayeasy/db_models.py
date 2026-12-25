"""Central import of all ORM models so Base.metadata is fully populated for Alembic."""

from stayeasy.core.database import Base
from stayeasy.modules.accounts.models import (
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
    "AuditLog",
    "Base",
    "Booking",
    "BookingOccupant",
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
