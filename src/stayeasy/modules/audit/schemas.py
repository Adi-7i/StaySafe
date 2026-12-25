"""Schemas for querying audit log entries."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    correlation_id: str | None
    occurred_at: datetime
