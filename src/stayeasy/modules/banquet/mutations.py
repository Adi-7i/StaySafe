"""Actor-scoped transactional replay for banquet operations."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import Header
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import ConflictError
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.payments.idempotency import compute_request_hash, find_operation_replay
from stayeasy.modules.payments.models import IdempotencyRecord

IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")
]


def perform_mutation[T: BaseModel](
    db: Session,
    actor: AuthenticatedActor,
    key: str,
    operation: str,
    target_id: uuid.UUID | None,
    payload: BaseModel,
    response: type[T],
    action: Callable[[], T],
    *,
    response_status: int = 200,
) -> T:
    scope = f"banquet:{operation}:{actor.user_id}"
    request_hash = compute_request_hash(
        {
            "target_id": str(target_id),
            "payload": payload.model_dump(mode="json", exclude_unset=True),
        }
    )
    try:
        with unit_of_work(db):
            replay = find_operation_replay(db, scope=scope, key=key, request_hash=request_hash)
            if replay is not None:
                return response.model_validate(replay.response_body)
            result = action()
            db.add(
                IdempotencyRecord(
                    scope=scope,
                    key=key,
                    request_hash=request_hash,
                    response_status=response_status,
                    response_body=result.model_dump(mode="json"),
                    created_by_id=actor.user_id,
                )
            )
            return result
    except (ConflictError, IntegrityError) as exc:
        if isinstance(exc, IntegrityError) and (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            != "uq_idempotency_scope_key"
        ):
            raise
        replay = find_operation_replay(db, scope=scope, key=key, request_hash=request_hash)
        if replay is None:
            raise
        return response.model_validate(replay.response_body)
