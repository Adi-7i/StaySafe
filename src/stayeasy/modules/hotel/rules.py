"""Pure operational condition transition rules (provisional pending confirmation)."""

from stayeasy.core.constants import OperationalState
from stayeasy.core.exceptions import ConflictError

# Provisional transition policy:
# - READY -> CLEANING | MAINTENANCE
# - CLEANING -> READY | MAINTENANCE
# - MAINTENANCE -> CLEANING | READY (cleaning recommended before returning to service)
ALLOWED_OPERATIONAL_TRANSITIONS: dict[OperationalState, frozenset[OperationalState]] = {
    OperationalState.READY: frozenset({OperationalState.CLEANING, OperationalState.MAINTENANCE}),
    OperationalState.CLEANING: frozenset({OperationalState.READY, OperationalState.MAINTENANCE}),
    OperationalState.MAINTENANCE: frozenset({OperationalState.CLEANING, OperationalState.READY}),
}


def ensure_operational_transition(current: OperationalState, target: OperationalState) -> None:
    """Validate room operational condition transition or raise ConflictError."""
    allowed = ALLOWED_OPERATIONAL_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ConflictError(
            f"Cannot transition room operational condition from "
            f"'{current.value}' to '{target.value}'.",
            code="invalid_operational_transition",
        )
