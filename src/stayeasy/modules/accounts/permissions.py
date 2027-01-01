"""Granular RBAC permissions and baseline role-permission matrix.

NOTE: The role-permission matrix below is a conservative DEVELOPMENT BASELINE
pending final hotel business confirmation before production rollout.
Uses consistent ``resource.action`` semantics across API, DB, and OpenAPI.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from stayeasy.core.constants import StaffRole


class Permission(StrEnum):
    """Granular backend permissions guarding sensitive actions."""

    # Staff, Roles & Audit (implemented in Phase 04)
    STAFF_READ = "staff.read"
    STAFF_CREATE = "staff.create"
    STAFF_UPDATE = "staff.update"
    STAFF_ACTIVATE = "staff.activate"
    STAFF_DEACTIVATE = "staff.deactivate"
    STAFF_RESET_PASSWORD = "staff.reset_password"  # noqa: S105
    STAFF_REVOKE_SESSIONS = "staff.revoke_sessions"
    ROLES_READ = "roles.read"
    ROLES_MANAGE = "roles.manage"
    AUDIT_READ = "audit.read"

    # Hotel & Room Configuration (implemented in Phase 05)
    HOTEL_MANAGE = "hotel.manage"
    ROOMS_READ = "rooms.read"
    ROOMS_MANAGE = "rooms.manage"
    ROOMS_RATES_MANAGE = "rooms.rates_manage"
    ROOMS_STATE_UPDATE = "rooms.state_update"
    ROOMS_HISTORY_READ = "rooms.history_read"

    # Guests (implemented in Phase 06)
    GUESTS_READ = "guests.read"
    GUESTS_CREATE = "guests.create"
    GUESTS_UPDATE = "guests.update"
    GUESTS_MANAGE = "guests.manage"
    GUESTS_ARCHIVE = "guests.archive"
    GUESTS_REACTIVATE = "guests.reactivate"
    GUESTS_READ_SENSITIVE = "guests.read_sensitive"
    GUESTS_IDENTITY_READ = "guests.identity.read"
    GUESTS_IDENTITY_MANAGE = "guests.identity.manage"
    GUESTS_HISTORY_READ = "guests.history.read"

    # Bookings & Stays
    BOOKINGS_READ = "bookings.read"
    BOOKINGS_CREATE = "bookings.create"
    BOOKINGS_MANAGE = "bookings.manage"
    BOOKINGS_CANCEL = "bookings.cancel"
    BOOKINGS_OVERRIDE_RATE = "bookings.override_rate"
    # Stays & Operations (implemented in Phase 08)
    STAYS_READ = "stays.read"
    STAYS_CHECK_IN = "stays.check_in"
    STAYS_CHECK_OUT = "stays.check_out"
    STAYS_EXTEND = "stays.extend"
    STAYS_ROOM_CHANGE = "stays.room_change"
    STAYS_FORCE_CHECK_OUT = "stays.force_check_out"
    STAYS_OCCUPANCY_READ = "stays.occupancy.read"
    STAYS_HISTORY_READ = "stays.history.read"

    # Payments & Financial Ledger (implemented in Phase 09)
    PAYMENTS_READ = "payments.read"
    PAYMENTS_RECORD = "payments.record"
    PAYMENTS_HISTORY_READ = "payments.history.read"
    PAYMENTS_REFUND = "payments.refund"
    PAYMENTS_REVERSE = "payments.reverse"
    PAYMENTS_DISCOUNT_APPLY = "payments.discount.apply"
    PAYMENTS_ADJUST = "payments.adjust"
    PAYMENTS_RECONCILE = "payments.reconcile"

    # Dashboard, Search & Reports (implemented in Phase 10)
    DASHBOARD_READ = "dashboard.read"
    DASHBOARD_FINANCIAL_READ = "dashboard.financial.read"
    SEARCH_GUESTS = "search.guests"
    SEARCH_RESERVATIONS = "search.reservations"
    SEARCH_STAYS = "search.stays"
    REPORTS_READ = "reports.read"
    REPORTS_OCCUPANCY_READ = "reports.occupancy.read"
    REPORTS_ARRIVALS_READ = "reports.arrivals.read"
    REPORTS_DEPARTURES_READ = "reports.departures.read"
    REPORTS_RESERVATIONS_READ = "reports.reservations.read"
    REPORTS_COLLECTIONS_READ = "reports.collections.read"
    REPORTS_OUTSTANDING_READ = "reports.outstanding.read"

    # Banquet configuration (V1.1 B02)
    BANQUET_HALLS_READ = "banquet.halls.read"
    BANQUET_HALLS_CREATE = "banquet.halls.create"
    BANQUET_HALLS_UPDATE = "banquet.halls.update"
    BANQUET_HALLS_ACTIVATE = "banquet.halls.activate"
    BANQUET_HALLS_DEACTIVATE = "banquet.halls.deactivate"
    BANQUET_HALLS_MAINTENANCE_MANAGE = "banquet.halls.maintenance.manage"
    BANQUET_RATES_READ = "banquet.rates.read"
    BANQUET_RATES_MANAGE = "banquet.rates.manage"
    BANQUET_EVENT_TYPES_READ = "banquet.event_types.read"
    BANQUET_EVENT_TYPES_MANAGE = "banquet.event_types.manage"
    BANQUET_HISTORY_READ = "banquet.history.read"
    BANQUET_AVAILABILITY_READ = "banquet.availability.read"
    BANQUET_ALLOCATIONS_READ = "banquet.allocations.read"
    BANQUET_MAINTENANCE_READ = "banquet.maintenance.read"
    BANQUET_MAINTENANCE_MANAGE = "banquet.maintenance.manage"
    BANQUET_ALLOCATION_HISTORY_READ = "banquet.allocation_history.read"
    BANQUET_CUSTOMERS_READ = "banquet.customers.read"
    BANQUET_CUSTOMERS_CREATE = "banquet.customers.create"
    BANQUET_CUSTOMERS_UPDATE = "banquet.customers.update"
    BANQUET_CUSTOMERS_CONTACTS_READ = "banquet.customers.contacts.read"
    BANQUET_BOOKINGS_READ = "banquet.bookings.read"
    BANQUET_BOOKINGS_CREATE = "banquet.bookings.create"
    BANQUET_BOOKINGS_UPDATE = "banquet.bookings.update"
    BANQUET_BOOKINGS_CONFIRM = "banquet.bookings.confirm"
    BANQUET_BOOKINGS_RESCHEDULE = "banquet.bookings.reschedule"
    BANQUET_BOOKINGS_CHANGE_HALL = "banquet.bookings.change_hall"
    BANQUET_BOOKINGS_EXTEND = "banquet.bookings.extend"
    BANQUET_BOOKINGS_CANCEL = "banquet.bookings.cancel"
    BANQUET_EVENTS_START = "banquet.events.start"
    BANQUET_EVENTS_COMPLETE = "banquet.events.complete"
    BANQUET_BOOKINGS_HISTORY_READ = "banquet.bookings.history.read"
    BANQUET_FINANCIAL_READ = "banquet.financial.read"
    BANQUET_FINANCIAL_HISTORY_READ = "banquet.financial.history.read"
    BANQUET_CHARGES_MANAGE = "banquet.charges.manage"
    BANQUET_PAYMENTS_RECORD = "banquet.payments.record"
    BANQUET_PAYMENTS_HISTORY_READ = "banquet.payments.history.read"
    BANQUET_DISCOUNTS_APPLY = "banquet.discounts.apply"
    BANQUET_REFUNDS_RECORD = "banquet.refunds.record"
    BANQUET_PAYMENTS_REVERSE = "banquet.payments.reverse"
    BANQUET_FINANCIAL_ADJUST = "banquet.financial.adjust"
    BANQUET_FINANCIAL_DUE_DATE = "banquet.financial.due_date"
    BANQUET_FINANCIAL_RECONCILE = "banquet.financial.reconcile"

    BANQUET_CALENDAR_READ = "banquet.calendar.read"
    BANQUET_DASHBOARD_READ = "banquet.dashboard.read"
    BANQUET_SEARCH_READ = "banquet.search.read"
    BANQUET_DASHBOARD_FINANCIAL_READ = "banquet.dashboard.financial.read"
    BANQUET_REPORTS_BOOKINGS_READ = "banquet.reports.bookings.read"
    BANQUET_REPORTS_UTILISATION_READ = "banquet.reports.utilisation.read"
    BANQUET_REPORTS_COLLECTIONS_READ = "banquet.reports.collections.read"
    BANQUET_REPORTS_OUTSTANDING_READ = "banquet.reports.outstanding.read"
    DASHBOARD_COMBINED_READ = "dashboard.combined.read"


@dataclass(frozen=True, slots=True)
class PermissionMeta:
    permission: Permission
    description: str
    is_implemented: bool


PERMISSION_CATALOG: tuple[PermissionMeta, ...] = (
    # Phase 04 core auth/RBAC/audit
    PermissionMeta(Permission.STAFF_READ, "View staff accounts and profiles.", True),
    PermissionMeta(Permission.STAFF_CREATE, "Create new staff accounts.", True),
    PermissionMeta(Permission.STAFF_UPDATE, "Update staff profile details.", True),
    PermissionMeta(Permission.STAFF_ACTIVATE, "Activate disabled staff accounts.", True),
    PermissionMeta(Permission.STAFF_DEACTIVATE, "Deactivate staff accounts.", True),
    PermissionMeta(Permission.STAFF_RESET_PASSWORD, "Reset another staff member's password.", True),
    PermissionMeta(Permission.STAFF_REVOKE_SESSIONS, "Revoke a staff member's sessions.", True),
    PermissionMeta(Permission.ROLES_READ, "View roles and permission catalog.", True),
    PermissionMeta(Permission.ROLES_MANAGE, "Assign roles and modify permissions.", True),
    PermissionMeta(Permission.AUDIT_READ, "View security and operational audit records.", True),
    # Property & Room Management (Phase 05)
    PermissionMeta(Permission.HOTEL_MANAGE, "Manage single-hotel configuration.", True),
    PermissionMeta(Permission.ROOMS_READ, "View floors, room types, rooms, overview.", True),
    PermissionMeta(Permission.ROOMS_MANAGE, "Create/update/toggle floors, types, rooms.", True),
    PermissionMeta(
        Permission.ROOMS_RATES_MANAGE, "Configure room type base rates & room overrides.", True
    ),
    PermissionMeta(Permission.ROOMS_STATE_UPDATE, "Update cleaning/maintenance states.", True),
    PermissionMeta(
        Permission.ROOMS_HISTORY_READ, "View room configuration and condition history.", True
    ),
    # Guest Management (Phase 06)
    PermissionMeta(Permission.GUESTS_READ, "Search and view guest profiles (masked).", True),
    PermissionMeta(Permission.GUESTS_CREATE, "Create new guest profiles.", True),
    PermissionMeta(Permission.GUESTS_UPDATE, "Update operational guest profiles.", True),
    PermissionMeta(Permission.GUESTS_MANAGE, "Full operational guest management.", True),
    PermissionMeta(Permission.GUESTS_ARCHIVE, "Archive guest profiles without deletion.", True),
    PermissionMeta(Permission.GUESTS_REACTIVATE, "Reactivate archived guest profiles.", True),
    PermissionMeta(Permission.GUESTS_READ_SENSITIVE, "View sensitive guest details.", True),
    PermissionMeta(
        Permission.GUESTS_IDENTITY_READ, "View masked guest identification references.", True
    ),
    PermissionMeta(
        Permission.GUESTS_IDENTITY_MANAGE, "Record/update masked guest ID references.", True
    ),
    PermissionMeta(Permission.GUESTS_HISTORY_READ, "View guest operational history.", True),
    PermissionMeta(Permission.BOOKINGS_READ, "View bookings, arrivals, departures.", True),
    PermissionMeta(Permission.BOOKINGS_CREATE, "Create reservations and walk-ins.", True),
    PermissionMeta(Permission.BOOKINGS_MANAGE, "Confirm/amend reservations.", True),
    PermissionMeta(Permission.BOOKINGS_CANCEL, "Cancel reservations preserving history.", True),
    PermissionMeta(Permission.BOOKINGS_OVERRIDE_RATE, "Override nightly booking rate.", True),
    PermissionMeta(Permission.STAYS_READ, "View stays and active room assignments.", True),
    PermissionMeta(Permission.STAYS_CHECK_IN, "Check guests in.", True),
    PermissionMeta(Permission.STAYS_CHECK_OUT, "Check guests out.", True),
    PermissionMeta(Permission.STAYS_EXTEND, "Extend active stays.", True),
    PermissionMeta(Permission.STAYS_ROOM_CHANGE, "Change allocated room during stay.", True),
    PermissionMeta(Permission.STAYS_FORCE_CHECK_OUT, "Override balance check on checkout.", True),
    PermissionMeta(
        Permission.STAYS_OCCUPANCY_READ,
        "View arrivals, departures, in-house guests, and live occupancy.",
        True,
    ),
    PermissionMeta(
        Permission.STAYS_HISTORY_READ,
        "View stay lifecycle history and room assignment trail.",
        True,
    ),
    PermissionMeta(Permission.PAYMENTS_READ, "View payment records and balances.", True),
    PermissionMeta(Permission.PAYMENTS_RECORD, "Record incoming advance/partial payments.", True),
    PermissionMeta(
        Permission.PAYMENTS_HISTORY_READ,
        "View chronological financial ledger history.",
        True,
    ),
    PermissionMeta(Permission.PAYMENTS_REFUND, "Record authorized refunds.", True),
    PermissionMeta(Permission.PAYMENTS_REVERSE, "Record authorized payment reversals.", True),
    PermissionMeta(
        Permission.PAYMENTS_DISCOUNT_APPLY,
        "Apply authorized accommodation discounts.",
        True,
    ),
    PermissionMeta(
        Permission.PAYMENTS_ADJUST,
        "Apply authorized charge adjustments.",
        True,
    ),
    PermissionMeta(
        Permission.PAYMENTS_RECONCILE,
        "Run internal booking financial reconciliation checks.",
        True,
    ),
    PermissionMeta(Permission.DASHBOARD_READ, "View operational dashboard summary.", True),
    PermissionMeta(
        Permission.DASHBOARD_FINANCIAL_READ,
        "View financial summary metrics inside the dashboard.",
        True,
    ),
    PermissionMeta(Permission.SEARCH_GUESTS, "Search guest profiles in global search.", True),
    PermissionMeta(
        Permission.SEARCH_RESERVATIONS,
        "Search reservations in centralized/global search.",
        True,
    ),
    PermissionMeta(Permission.SEARCH_STAYS, "Search active and historical stays.", True),
    PermissionMeta(Permission.REPORTS_READ, "View operational and financial reports.", True),
    PermissionMeta(Permission.REPORTS_OCCUPANCY_READ, "View occupancy reports.", True),
    PermissionMeta(Permission.REPORTS_ARRIVALS_READ, "View daily check-in reports.", True),
    PermissionMeta(Permission.REPORTS_DEPARTURES_READ, "View daily check-out reports.", True),
    PermissionMeta(
        Permission.REPORTS_RESERVATIONS_READ,
        "View reservation summary reports.",
        True,
    ),
    PermissionMeta(
        Permission.REPORTS_COLLECTIONS_READ,
        "View daily collection financial reports.",
        True,
    ),
    PermissionMeta(
        Permission.REPORTS_OUTSTANDING_READ,
        "View outstanding balance financial reports.",
        True,
    ),
    PermissionMeta(
        Permission.BANQUET_HALLS_READ, "View banquet halls and layout capacities.", True
    ),
    PermissionMeta(Permission.BANQUET_HALLS_CREATE, "Create banquet hall inventory.", True),
    PermissionMeta(Permission.BANQUET_HALLS_UPDATE, "Configure banquet halls and layouts.", True),
    PermissionMeta(Permission.BANQUET_HALLS_ACTIVATE, "Activate banquet halls.", True),
    PermissionMeta(Permission.BANQUET_HALLS_DEACTIVATE, "Deactivate banquet halls.", True),
    PermissionMeta(
        Permission.BANQUET_HALLS_MAINTENANCE_MANAGE,
        "Change current banquet hall operational condition.",
        True,
    ),
    PermissionMeta(Permission.BANQUET_RATES_READ, "View banquet hall rate configuration.", True),
    PermissionMeta(Permission.BANQUET_RATES_MANAGE, "Configure banquet hall rates.", True),
    PermissionMeta(Permission.BANQUET_EVENT_TYPES_READ, "View banquet event types.", True),
    PermissionMeta(Permission.BANQUET_EVENT_TYPES_MANAGE, "Configure banquet event types.", True),
    PermissionMeta(
        Permission.BANQUET_HISTORY_READ, "View authorized banquet configuration history.", True
    ),
    PermissionMeta(Permission.BANQUET_AVAILABILITY_READ, "Search banquet hall availability.", True),
    PermissionMeta(
        Permission.BANQUET_ALLOCATIONS_READ, "View blocked banquet hall intervals.", True
    ),
    PermissionMeta(
        Permission.BANQUET_MAINTENANCE_READ, "View dated banquet maintenance blocks.", True
    ),
    PermissionMeta(
        Permission.BANQUET_MAINTENANCE_MANAGE, "Create, change and release dated maintenance.", True
    ),
    PermissionMeta(
        Permission.BANQUET_ALLOCATION_HISTORY_READ,
        "View authorized banquet scheduling history.",
        True,
    ),
    PermissionMeta(Permission.BANQUET_CUSTOMERS_READ, "Read banquet customer summaries.", True),
    PermissionMeta(Permission.BANQUET_CUSTOMERS_CREATE, "Register banquet customers.", True),
    PermissionMeta(Permission.BANQUET_CUSTOMERS_UPDATE, "Update banquet customer profiles.", True),
    PermissionMeta(
        Permission.BANQUET_CUSTOMERS_CONTACTS_READ,
        "Read and search protected banquet contacts.",
        True,
    ),
    PermissionMeta(Permission.BANQUET_BOOKINGS_READ, "Read banquet bookings.", True),
    PermissionMeta(Permission.BANQUET_BOOKINGS_CREATE, "Create banquet bookings.", True),
    PermissionMeta(Permission.BANQUET_BOOKINGS_UPDATE, "Amend banquet event details.", True),
    PermissionMeta(Permission.BANQUET_BOOKINGS_CONFIRM, "Confirm banquet bookings.", True),
    PermissionMeta(Permission.BANQUET_BOOKINGS_RESCHEDULE, "Reschedule banquet bookings.", True),
    PermissionMeta(
        Permission.BANQUET_BOOKINGS_CHANGE_HALL, "Change the hall on a pre-event booking.", True
    ),
    PermissionMeta(Permission.BANQUET_BOOKINGS_EXTEND, "Extend banquet events.", True),
    PermissionMeta(Permission.BANQUET_BOOKINGS_CANCEL, "Cancel pre-event banquet bookings.", True),
    PermissionMeta(
        Permission.BANQUET_EVENTS_START, "Record actual banquet event commencement.", True
    ),
    PermissionMeta(
        Permission.BANQUET_EVENTS_COMPLETE, "Record actual banquet event completion.", True
    ),
    PermissionMeta(
        Permission.BANQUET_BOOKINGS_HISTORY_READ, "Read protected banquet booking history.", True
    ),
    PermissionMeta(Permission.BANQUET_FINANCIAL_READ, "Read banquet financial balances.", True),
    PermissionMeta(
        Permission.BANQUET_FINANCIAL_HISTORY_READ,
        "Read banquet charge and adjustment history.",
        True,
    ),
    PermissionMeta(
        Permission.BANQUET_CHARGES_MANAGE, "Post agreed banquet hall and additional charges.", True
    ),
    PermissionMeta(Permission.BANQUET_PAYMENTS_RECORD, "Record banquet receipts.", True),
    PermissionMeta(Permission.BANQUET_PAYMENTS_HISTORY_READ, "Read banquet payment history.", True),
    PermissionMeta(
        Permission.BANQUET_DISCOUNTS_APPLY, "Approve and apply fixed banquet discounts.", True
    ),
    PermissionMeta(
        Permission.BANQUET_REFUNDS_RECORD, "Approve and record completed banquet refunds.", True
    ),
    PermissionMeta(
        Permission.BANQUET_PAYMENTS_REVERSE,
        "Approve and reverse whole unrefunded banquet receipts.",
        True,
    ),
    PermissionMeta(
        Permission.BANQUET_FINANCIAL_ADJUST, "Apply authorized banquet charge adjustments.", True
    ),
    PermissionMeta(
        Permission.BANQUET_FINANCIAL_DUE_DATE, "Record agreed banquet payment due dates.", True
    ),
    PermissionMeta(
        Permission.BANQUET_FINANCIAL_RECONCILE, "Reconcile banquet financial records.", True
    ),
    PermissionMeta(
        Permission.BANQUET_CALENDAR_READ, "Read banquet calendar and hall schedules.", True
    ),
    PermissionMeta(Permission.BANQUET_DASHBOARD_READ, "Read banquet operational dashboard.", True),
    PermissionMeta(Permission.BANQUET_SEARCH_READ, "Search banquet bookings.", True),
    PermissionMeta(
        Permission.BANQUET_DASHBOARD_FINANCIAL_READ, "Read banquet financial dashboard.", True
    ),
    PermissionMeta(Permission.BANQUET_REPORTS_BOOKINGS_READ, "Read banquet booking reports.", True),
    PermissionMeta(
        Permission.BANQUET_REPORTS_UTILISATION_READ, "Read banquet utilisation reports.", True
    ),
    PermissionMeta(
        Permission.BANQUET_REPORTS_COLLECTIONS_READ, "Read banquet collections reports.", True
    ),
    PermissionMeta(
        Permission.BANQUET_REPORTS_OUTSTANDING_READ,
        "Read banquet outstanding balance reports.",
        True,
    ),
    PermissionMeta(Permission.DASHBOARD_COMBINED_READ, "Read the combined hotel dashboard.", True),
)


_RECEPTIONIST_PERMS: frozenset[Permission] = frozenset(
    {
        Permission.BANQUET_CUSTOMERS_READ,
        Permission.BANQUET_CUSTOMERS_CREATE,
        Permission.BANQUET_CUSTOMERS_UPDATE,
        Permission.BANQUET_BOOKINGS_READ,
        Permission.BANQUET_BOOKINGS_CREATE,
        Permission.BANQUET_EVENTS_START,
        Permission.BANQUET_EVENTS_COMPLETE,
        Permission.BANQUET_CALENDAR_READ,
        Permission.BANQUET_SEARCH_READ,
        Permission.BANQUET_FINANCIAL_READ,
        Permission.BANQUET_PAYMENTS_RECORD,
        Permission.BANQUET_PAYMENTS_HISTORY_READ,
        Permission.BANQUET_AVAILABILITY_READ,
        Permission.BANQUET_ALLOCATIONS_READ,
        Permission.BANQUET_HALLS_READ,
        Permission.BANQUET_RATES_READ,
        Permission.BANQUET_EVENT_TYPES_READ,
        Permission.ROOMS_READ,
        Permission.ROOMS_STATE_UPDATE,
        Permission.GUESTS_READ,
        Permission.GUESTS_CREATE,
        Permission.GUESTS_UPDATE,
        Permission.GUESTS_MANAGE,
        Permission.GUESTS_IDENTITY_READ,
        Permission.GUESTS_IDENTITY_MANAGE,
        Permission.BOOKINGS_READ,
        Permission.BOOKINGS_CREATE,
        Permission.BOOKINGS_MANAGE,
        Permission.BOOKINGS_CANCEL,
        Permission.STAYS_READ,
        Permission.STAYS_CHECK_IN,
        Permission.STAYS_CHECK_OUT,
        Permission.STAYS_EXTEND,
        Permission.STAYS_ROOM_CHANGE,
        Permission.STAYS_OCCUPANCY_READ,
        Permission.PAYMENTS_READ,
        Permission.PAYMENTS_RECORD,
        Permission.PAYMENTS_HISTORY_READ,
        Permission.DASHBOARD_READ,
        Permission.SEARCH_GUESTS,
        Permission.SEARCH_RESERVATIONS,
        Permission.SEARCH_STAYS,
        Permission.REPORTS_ARRIVALS_READ,
        Permission.REPORTS_DEPARTURES_READ,
    }
)

_MANAGER_PERMS: frozenset[Permission] = _RECEPTIONIST_PERMS | frozenset(
    {
        Permission.BANQUET_CUSTOMERS_CONTACTS_READ,
        Permission.BANQUET_BOOKINGS_UPDATE,
        Permission.BANQUET_BOOKINGS_CONFIRM,
        Permission.BANQUET_BOOKINGS_RESCHEDULE,
        Permission.BANQUET_BOOKINGS_CHANGE_HALL,
        Permission.BANQUET_BOOKINGS_EXTEND,
        Permission.BANQUET_BOOKINGS_CANCEL,
        Permission.BANQUET_BOOKINGS_HISTORY_READ,
        Permission.BANQUET_DASHBOARD_READ,
        Permission.BANQUET_DASHBOARD_FINANCIAL_READ,
        Permission.BANQUET_REPORTS_BOOKINGS_READ,
        Permission.BANQUET_REPORTS_UTILISATION_READ,
        Permission.BANQUET_REPORTS_COLLECTIONS_READ,
        Permission.BANQUET_REPORTS_OUTSTANDING_READ,
        Permission.BANQUET_FINANCIAL_HISTORY_READ,
        Permission.BANQUET_CHARGES_MANAGE,
        Permission.BANQUET_DISCOUNTS_APPLY,
        Permission.BANQUET_REFUNDS_RECORD,
        Permission.BANQUET_PAYMENTS_REVERSE,
        Permission.BANQUET_FINANCIAL_ADJUST,
        Permission.BANQUET_FINANCIAL_DUE_DATE,
        Permission.BANQUET_FINANCIAL_RECONCILE,
        Permission.BANQUET_HISTORY_READ,
        Permission.BANQUET_MAINTENANCE_READ,
        Permission.BANQUET_ALLOCATION_HISTORY_READ,
        Permission.STAFF_READ,
        Permission.ROLES_READ,
        Permission.AUDIT_READ,
        Permission.ROOMS_MANAGE,
        Permission.ROOMS_HISTORY_READ,
        Permission.GUESTS_ARCHIVE,
        Permission.GUESTS_REACTIVATE,
        Permission.GUESTS_HISTORY_READ,
        Permission.GUESTS_READ_SENSITIVE,
        Permission.BOOKINGS_OVERRIDE_RATE,
        Permission.STAYS_HISTORY_READ,
        Permission.STAYS_FORCE_CHECK_OUT,
        Permission.PAYMENTS_REFUND,
        Permission.PAYMENTS_REVERSE,
        Permission.PAYMENTS_DISCOUNT_APPLY,
        Permission.PAYMENTS_ADJUST,
        Permission.PAYMENTS_RECONCILE,
        Permission.DASHBOARD_FINANCIAL_READ,
        Permission.REPORTS_READ,
        Permission.REPORTS_OCCUPANCY_READ,
        Permission.REPORTS_RESERVATIONS_READ,
        Permission.REPORTS_COLLECTIONS_READ,
        Permission.REPORTS_OUTSTANDING_READ,
    }
)

_ADMIN_PERMS: frozenset[Permission] = frozenset(Permission)

PROVISIONAL_ROLE_PERMISSIONS: dict[StaffRole, frozenset[Permission]] = {
    StaffRole.RECEPTIONIST: _RECEPTIONIST_PERMS,
    StaffRole.MANAGER: _MANAGER_PERMS,
    StaffRole.ADMIN: _ADMIN_PERMS,
}

ROLE_METADATA: dict[StaffRole, tuple[str, str]] = {
    StaffRole.ADMIN: (
        "Administrator",
        "Full application administration, staff accounts, RBAC, and audit access.",
    ),
    StaffRole.MANAGER: (
        "Manager",
        "Reception operations, room states, reports, and approved financial actions.",
    ),
    StaffRole.RECEPTIONIST: (
        "Receptionist",
        "Front-desk rooms, guests, bookings, check-in/out, and recorded payments.",
    ),
}


def split_permission_code(permission: Permission) -> tuple[str, str]:
    resource, action = permission.value.split(".", 1)
    return resource, action


def compute_effective_permissions(
    role: StaffRole | None = None,
    *,
    role_permissions: Iterable[Permission] = (),
    granted: Iterable[Permission] = (),
    denied: Iterable[Permission] = (),
) -> frozenset[Permission]:
    """Compute effective permissions from assigned roles + per-user allow/deny overrides."""
    base: set[Permission] = set(role_permissions)
    if not base and role is not None:
        base.update(PROVISIONAL_ROLE_PERMISSIONS[role])
    base.update(granted)
    base.difference_update(denied)
    return frozenset(base)
