"""Independent chronological reconciliation of banquet ledger and audit evidence."""

import uuid
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from stayeasy.core.money import ZERO_MONEY
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet import bookings, financials
from stayeasy.modules.banquet.financial_models import (
    FINANCIAL_AUDIT_TARGET,
    BanquetFinancialEntry,
    EntryKind,
)
from stayeasy.modules.banquet.financial_schemas import FinancialReconciliation, ReconciliationIssue


def reconcile(db: Session, booking_id: uuid.UUID) -> FinancialReconciliation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    account = financials.find_account(db, booking.id)
    balance = financials.balance_for(db, booking, account)
    if account is None:
        return FinancialReconciliation(
            balance=balance, entries_checked=0, reconciled=True, issues=[]
        )

    entries = db.scalars(
        select(BanquetFinancialEntry)
        .filter_by(account_id=account.id)
        .order_by(BanquetFinancialEntry.sequence_no)
    ).all()
    audited = db.execute(
        select(
            AuditLog.action,
            AuditLog.actor_id,
            AuditLog.new_values["entry"]["id"].as_string(),
            AuditLog.new_values["entry"]["amount"].as_string(),
            AuditLog.new_values["entry"]["account_id"].as_string(),
        ).where(
            AuditLog.target_type == FINANCIAL_AUDIT_TARGET,
            AuditLog.target_id == str(booking.id),
            AuditLog.new_values["entry"]["id"].as_string().is_not(None),
        )
    ).all()
    audit_by_entry: dict[str, list[tuple[str, uuid.UUID | None, str | None, str | None]]] = (
        defaultdict(list)
    )
    for action, actor_id, entry_id, amount, account_id in audited:
        if entry_id is not None:
            audit_by_entry[entry_id].append((action, actor_id, amount, account_id))

    issues: list[ReconciliationIssue] = []
    totals: dict[EntryKind, Decimal] = defaultdict(lambda: ZERO_MONEY)
    seen: dict[uuid.UUID, BanquetFinancialEntry] = {}
    offsets: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO_MONEY)
    due_date = None

    for entry in entries:
        payable_before = (
            totals[EntryKind.HALL_CHARGE]
            + totals[EntryKind.ADDITIONAL_CHARGE]
            + totals[EntryKind.CHARGE_ADJUSTMENT]
            - totals[EntryKind.DISCOUNT]
        )
        if entry.kind == EntryKind.DISCOUNT and (
            entry.payable_before != payable_before
            or entry.payable_after != payable_before - entry.amount
        ):
            issues.append(ReconciliationIssue(code="discount_snapshot_mismatch", entry_id=entry.id))
        totals[entry.kind] += entry.amount

        if entry.related_id is not None:
            original = seen.get(entry.related_id)
            offsets[entry.related_id] += entry.amount
            consumed = offsets[entry.related_id]
            if original is None or original.kind != entry.related_kind:
                issues.append(ReconciliationIssue(code="invalid_related_entry", entry_id=entry.id))
            elif original.kind == EntryKind.PAYMENT and (
                consumed > original.amount
                or entry.occurred_at < original.occurred_at
                or (entry.kind == EntryKind.REVERSAL and entry.amount != original.amount)
            ):
                issues.append(
                    ReconciliationIssue(code="receipt_offset_mismatch", entry_id=entry.id)
                )
            elif (
                original.kind in financials.CHARGE_KINDS and original.amount + consumed < ZERO_MONEY
            ) or (
                original.kind == EntryKind.DISCOUNT
                and not ZERO_MONEY <= consumed <= original.amount
            ):
                issues.append(ReconciliationIssue(code="charge_offset_mismatch", entry_id=entry.id))

        if entry.kind == EntryKind.DUE_DATE:
            due_date = entry.due_date
        evidence = audit_by_entry.pop(str(entry.id), [])
        if evidence != [
            (
                f"banquet.financial.{entry.kind}",
                entry.recorded_by_id,
                str(entry.amount),
                str(entry.account_id),
            )
        ]:
            issues.append(ReconciliationIssue(code="audit_evidence_mismatch", entry_id=entry.id))
        seen[entry.id] = entry

    if audit_by_entry:
        issues.append(ReconciliationIssue(code="unmatched_financial_audit"))

    persisted_totals = financials.financial_totals(db, account.id)
    if any(persisted_totals.get(kind, ZERO_MONEY) != totals[kind] for kind in EntryKind):
        issues.append(ReconciliationIssue(code="entry_totals_mismatch"))

    # The SQL grouping also distinguishes a genuine zero hall charge from no posted hall charge.
    hall_posted = any(entry.kind == EntryKind.HALL_CHARGE for entry in entries)
    if not hall_posted:
        totals.pop(EntryKind.HALL_CHARGE, None)
    expected = financials.derive_balance(
        booking.id,
        account.id,
        account.currency_code,
        dict(totals),
        due_date=due_date,
    )
    if balance.model_dump(exclude={"overdue"}) != expected.model_dump(exclude={"overdue"}):
        issues.append(ReconciliationIssue(code="balance_mismatch"))
    if balance.net_payable is not None and balance.net_payable < ZERO_MONEY:
        issues.append(ReconciliationIssue(code="negative_payable"))
    return FinancialReconciliation(
        balance=balance,
        entries_checked=len(entries),
        reconciled=not issues,
        issues=issues,
    )
