"""HTTP endpoint for querying immutable audit logs."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.constants import StaffRole
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.schemas import AuditLogResponse
from stayeasy.modules.audit.service import list_audit_logs
from stayeasy.modules.banquet.allocation_models import (
    MAINTENANCE_AUDIT_TARGET,
    RESERVATION_AUDIT_TARGET,
)
from stayeasy.modules.banquet.booking_models import BOOKING_AUDIT_TARGET, CUSTOMER_AUDIT_TARGET
from stayeasy.modules.banquet.financial_models import FINANCIAL_AUDIT_TARGET
from stayeasy.modules.banquet.models import (
    EVENT_TYPE_AUDIT_TARGET,
    HALL_AUDIT_TARGET,
    RATE_AUDIT_TARGET,
)

router = APIRouter(prefix="/audit-logs", tags=["Audit"])
_ACCOUNT_AUDIT_TARGETS = ("staff_user", "staff_session", "role", "endpoint")


@router.get("", response_model=PageResponse[AuditLogResponse], summary="List audit logs")
def get_audit_logs(
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.AUDIT_READ))],
    target_type: str | None = Query(default=None, max_length=64),
    target_id: str | None = Query(default=None, max_length=64),
    action: str | None = Query(default=None, max_length=80),
    actor_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[AuditLogResponse]:
    configuration_history = Permission.BANQUET_HISTORY_READ
    scheduling_history = Permission.BANQUET_ALLOCATION_HISTORY_READ
    intervals = Permission.BANQUET_ALLOCATIONS_READ
    banquet_permissions = (
        (
            FINANCIAL_AUDIT_TARGET,
            (
                Permission.BANQUET_FINANCIAL_READ,
                Permission.BANQUET_FINANCIAL_HISTORY_READ,
                Permission.BANQUET_PAYMENTS_HISTORY_READ,
            ),
        ),
        (
            BOOKING_AUDIT_TARGET,
            (Permission.BANQUET_BOOKINGS_READ, Permission.BANQUET_BOOKINGS_HISTORY_READ),
        ),
        (
            CUSTOMER_AUDIT_TARGET,
            (Permission.BANQUET_CUSTOMERS_READ, Permission.BANQUET_BOOKINGS_HISTORY_READ),
        ),
        (HALL_AUDIT_TARGET, (configuration_history, Permission.BANQUET_HALLS_READ)),
        (RATE_AUDIT_TARGET, (configuration_history, Permission.BANQUET_RATES_READ)),
        (EVENT_TYPE_AUDIT_TARGET, (configuration_history, Permission.BANQUET_EVENT_TYPES_READ)),
        (RESERVATION_AUDIT_TARGET, (scheduling_history, intervals)),
        (
            MAINTENANCE_AUDIT_TARGET,
            (scheduling_history, intervals, Permission.BANQUET_MAINTENANCE_READ),
        ),
    )
    excluded = tuple(
        target
        for target, permissions in banquet_permissions
        if not all(actor.has_permission(permission) for permission in permissions)
    )
    if not (actor.has_role(StaffRole.ADMIN) and actor.has_permission(Permission.STAFF_READ)):
        excluded += _ACCOUNT_AUDIT_TARGETS
    items, total = list_audit_logs(
        db,
        target_type=target_type,
        excluded_target_types=excluded,
        target_id=target_id,
        action=action,
        actor_id=actor_id,
        limit=limit,
        offset=offset,
    )
    return PageResponse(
        items=[AuditLogResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
