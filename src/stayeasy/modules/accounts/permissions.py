"""Granular permissions and provisional default role-permission mapping.

NOTE: The role-permission matrix below is PROVISIONAL and pending final
business confirmation before production rollout.
"""

from collections.abc import Iterable
from enum import StrEnum

from stayeasy.core.constants import StaffRole


class Permission(StrEnum):
    """Granular backend permissions guarding sensitive actions."""

    # Accounts & Audit
    ACCOUNTS_MANAGE = "accounts:manage"
    ACCOUNTS_VIEW = "accounts:view"
    AUDIT_VIEW = "audit:view"

    # Hotel & Room Configuration
    HOTEL_MANAGE = "hotel:manage"
    ROOMS_VIEW = "rooms:view"
    ROOMS_MANAGE = "rooms:manage"
    ROOMS_STATE_UPDATE = "rooms:state_update"

    # Guests
    GUESTS_VIEW = "guests:view"
    GUESTS_MANAGE = "guests:manage"
    GUESTS_VIEW_SENSITIVE = "guests:view_sensitive"

    # Bookings & Stays
    BOOKINGS_VIEW = "bookings:view"
    BOOKINGS_CREATE = "bookings:create"
    BOOKINGS_MANAGE = "bookings:manage"
    BOOKINGS_CANCEL = "bookings:cancel"
    BOOKINGS_OVERRIDE_RATE = "bookings:override_rate"
    STAYS_CHECK_IN = "stays:check_in"
    STAYS_CHECK_OUT = "stays:check_out"
    STAYS_EXTEND = "stays:extend"
    STAYS_ROOM_CHANGE = "stays:room_change"
    STAYS_FORCE_CHECK_OUT = "stays:force_check_out"

    # Payments
    PAYMENTS_VIEW = "payments:view"
    PAYMENTS_RECORD = "payments:record"
    PAYMENTS_REFUND = "payments:refund"
    PAYMENTS_REVERSE = "payments:reverse"

    # Reports & Availability
    DASHBOARD_VIEW = "dashboard:view"
    REPORTS_VIEW = "reports:view"


_RECEPTIONIST_PERMS: frozenset[Permission] = frozenset(
    {
        Permission.ROOMS_VIEW,
        Permission.ROOMS_STATE_UPDATE,
        Permission.GUESTS_VIEW,
        Permission.GUESTS_MANAGE,
        Permission.BOOKINGS_VIEW,
        Permission.BOOKINGS_CREATE,
        Permission.BOOKINGS_MANAGE,
        Permission.BOOKINGS_CANCEL,
        Permission.STAYS_CHECK_IN,
        Permission.STAYS_CHECK_OUT,
        Permission.STAYS_EXTEND,
        Permission.STAYS_ROOM_CHANGE,
        Permission.PAYMENTS_VIEW,
        Permission.PAYMENTS_RECORD,
        Permission.DASHBOARD_VIEW,
    }
)

_MANAGER_PERMS: frozenset[Permission] = _RECEPTIONIST_PERMS | frozenset(
    {
        Permission.ACCOUNTS_VIEW,
        Permission.AUDIT_VIEW,
        Permission.ROOMS_MANAGE,
        Permission.GUESTS_VIEW_SENSITIVE,
        Permission.BOOKINGS_OVERRIDE_RATE,
        Permission.STAYS_FORCE_CHECK_OUT,
        Permission.PAYMENTS_REFUND,
        Permission.PAYMENTS_REVERSE,
        Permission.REPORTS_VIEW,
    }
)

_ADMIN_PERMS: frozenset[Permission] = frozenset(Permission)

PROVISIONAL_ROLE_PERMISSIONS: dict[StaffRole, frozenset[Permission]] = {
    StaffRole.RECEPTIONIST: _RECEPTIONIST_PERMS,
    StaffRole.MANAGER: _MANAGER_PERMS,
    StaffRole.ADMIN: _ADMIN_PERMS,
}


def compute_effective_permissions(
    role: StaffRole,
    *,
    granted: Iterable[Permission] = (),
    denied: Iterable[Permission] = (),
) -> frozenset[Permission]:
    """Compute a staff member's effective permissions from role + overrides."""
    base = set(PROVISIONAL_ROLE_PERMISSIONS[role])
    base.update(granted)
    base.difference_update(denied)
    return frozenset(base)
