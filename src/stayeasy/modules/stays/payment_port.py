"""Payment balance integration boundary for checkout policy evaluation.

Distinguishes unavailable payment ledger information from a confirmed zero
balance so checkout never fabricates settlement or silently assumes paid=0.
"""

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.exceptions import ConflictError, ForbiddenError
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.payments.balance import (
    AdjustmentEntrySummary,
    BookingBalance,
    LedgerEntrySummary,
    calculate_balance,
)
from stayeasy.modules.payments.models import FinancialAdjustment, Payment

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BalanceLookupResult:
    """Explicit balance status distinguishing unavailable ledger from zero balance."""

    status: Literal["confirmed", "unavailable"]
    balance: BookingBalance | None
    reason: str | None = None

    @property
    def outstanding_balance(self) -> Decimal | None:
        return self.balance.outstanding_balance if self.balance is not None else None


class PaymentBalanceProvider(Protocol):
    """Port abstracting authoritative balance retrieval from stay checkout."""

    def get_booking_balance(
        self,
        db: Session,
        *,
        booking_id: uuid.UUID,
        expected_amount: Decimal,
    ) -> BalanceLookupResult: ...


class SqlAlchemyPaymentBalanceProvider:
    """Reads immutable payment ledger rows without fabricating zero balances on failure."""

    def get_booking_balance(
        self,
        db: Session,
        *,
        booking_id: uuid.UUID,
        expected_amount: Decimal,
    ) -> BalanceLookupResult:
        try:
            rows = db.execute(
                select(Payment.payment_type, Payment.amount).where(Payment.booking_id == booking_id)
            ).all()
            adj_rows = db.execute(
                select(FinancialAdjustment.adjustment_type, FinancialAdjustment.amount).where(
                    FinancialAdjustment.booking_id == booking_id
                )
            ).all()
        except SQLAlchemyError as exc:
            logger.warning(
                "payment_balance_unavailable",
                extra={"event": "payment_balance_unavailable", "error_type": type(exc).__name__},
            )
            return BalanceLookupResult(
                status="unavailable",
                balance=None,
                reason="Payment ledger query failed; balance could not be verified.",
            )
        summaries = [LedgerEntrySummary(payment_type=row[0], amount=row[1]) for row in rows]
        adjustments = [
            AdjustmentEntrySummary(adjustment_type=row[0], amount=row[1]) for row in adj_rows
        ]
        return BalanceLookupResult(
            status="confirmed",
            balance=calculate_balance(expected_amount, summaries, adjustments),
        )


def evaluate_checkout_balance_policy(
    result: BalanceLookupResult,
    *,
    settings: Settings,
    actor: AuthenticatedActor,
    override_balance_check: bool,
) -> None:
    """Enforce configured checkout settlement policy separate from balance math."""
    if result.status == "unavailable":
        if settings.allow_checkout_with_balance:
            return
        if not override_balance_check:
            raise ConflictError(
                "Cannot confirm checkout settlement because payment balance information is "
                "currently unavailable.",
                code="balance_verification_unavailable",
                details={"balance_status": "unavailable"},
            )
        if not actor.has_permission(Permission.STAYS_FORCE_CHECK_OUT):
            raise ForbiddenError(
                "Permission 'stays.force_check_out' is required to override balance verification.",
                code="force_checkout_forbidden",
            )
        return

    outstanding = result.outstanding_balance
    assert outstanding is not None  # status == 'confirmed' always carries a balance
    if outstanding > Decimal("0.00") and not settings.allow_checkout_with_balance:
        if not override_balance_check:
            raise ConflictError(
                f"Cannot check out with outstanding balance of {outstanding}.",
                code="outstanding_balance",
                details={
                    "balance_status": "confirmed",
                    "outstanding_balance": str(outstanding),
                },
            )
        if not actor.has_permission(Permission.STAYS_FORCE_CHECK_OUT):
            raise ForbiddenError(
                "Permission 'stays.force_check_out' is required to override balance check.",
                code="force_checkout_forbidden",
            )
