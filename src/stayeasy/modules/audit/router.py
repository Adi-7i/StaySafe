"""HTTP endpoint for querying immutable audit logs."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.schemas import AuditLogResponse
from stayeasy.modules.audit.service import list_audit_logs

router = APIRouter(prefix="/audit-logs", tags=["Audit"])


@router.get("", response_model=PageResponse[AuditLogResponse], summary="List audit logs")
def get_audit_logs(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.AUDIT_READ))],
    target_type: str | None = Query(default=None, max_length=64),
    target_id: str | None = Query(default=None, max_length=64),
    action: str | None = Query(default=None, max_length=80),
    actor_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[AuditLogResponse]:
    items, total = list_audit_logs(
        db,
        target_type=target_type,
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
