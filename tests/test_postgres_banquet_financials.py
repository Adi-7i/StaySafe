"""Financial integrity tests using independent transactions in owned PostgreSQL schemas."""

import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from typing import Any

import pytest
from httpx import Response
from psycopg.errors import CheckViolation
from sqlalchemy import Engine, event, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from tests.test_postgres_banquet import BanquetFixture, _body
from tests.test_postgres_banquet import banquet_fixture as banquet_fixture
from tests.test_postgres_banquet_booking import _at, _clock, _create, _inventory, _request

from stayeasy.core.constants import StaffRole
from stayeasy.core.database import unit_of_work
from stayeasy.core.time import utc_now
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet import financials
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState
from stayeasy.modules.banquet.financial_models import (
    FINANCIAL_AUDIT_TARGET,
    BanquetFinancialAccount,
    BanquetFinancialEntry,
    EntryKind,
)
from stayeasy.modules.banquet.models import BanquetHallRate, ChargingBasis
from stayeasy.modules.payments.models import IdempotencyRecord, Payment

pytestmark = pytest.mark.postgres
_REASON = "Synthetic agreed transaction"


def _booking_path(booking_id: uuid.UUID) -> str:
    return f"banquet/bookings/{booking_id}"


def _send(
    banquet: BanquetFixture,
    path: str,
    payload: Mapping[str, object],
    *,
    key: str | None = None,
    role: StaffRole = StaffRole.MANAGER,
) -> Response:
    response: Response = banquet.client.post(
        path,
        json=dict(payload),
        headers=banquet.headers(role, **{"Idempotency-Key": key or uuid.uuid4().hex}),
    )
    return response


def _record(
    banquet: BanquetFixture,
    booking_id: uuid.UUID,
    amount: str = "100.00",
    *,
    basis: ChargingBasis | None = None,
) -> dict[str, Any]:
    posted = _body(
        _send(
            banquet,
            f"{_booking_path(booking_id)}/hall-charge",
            {"amount": amount, "currency_code": "INR", "reason": _REASON},
        ),
        201,
    )
    if basis is not None:
        assert posted["entry"]["rate_basis"] == basis
    assert posted["balance"]["hall_charge"] == amount
    return posted


def _payment(amount: str, method: str = "cash") -> dict[str, object]:
    return {
        "amount": amount,
        "currency_code": "INR",
        "method": method,
        "occurred_at": (utc_now() - timedelta(seconds=3)).isoformat(),
    }


def _reason(amount: str) -> dict[str, object]:
    return {"amount": amount, "currency_code": "INR", "reason": _REASON}


def _additional(amount: str = "10.00") -> dict[str, object]:
    return {
        "description": "Agreed equipment usage",
        "unit_price": amount,
        "quantity": 1,
        "currency_code": "INR",
        "reason": _REASON,
    }


def _summary(banquet: BanquetFixture, booking_id: uuid.UUID) -> dict[str, Any]:
    return _body(banquet.client.get(f"{_booking_path(booking_id)}/balance"), 200)


def _assert_reconciles(
    banquet: BanquetFixture, booking_id: uuid.UUID, entries: int
) -> dict[str, Any]:
    result = _body(banquet.client.get(f"{_booking_path(booking_id)}/reconciliation"), 200)
    assert result["reconciled"] is True, result
    assert result["entries_checked"] == entries and result["issues"] == []
    assert result["balance"] == _summary(banquet, booking_id)
    return dict(result["balance"])


@pytest.mark.parametrize("basis", list(ChargingBasis))
def test_hall_total_uses_agreement_across_rate_changes(
    banquet: BanquetFixture,
    basis: ChargingBasis,
) -> None:
    data = _inventory(banquet)
    with banquet.factory() as db, unit_of_work(db):
        rate = db.get(BanquetHallRate, data.rates[0])
        assert rate is not None
        rate.charging_basis = basis
    booking = _create(banquet, _request(data, 60, 137))
    assert _summary(banquet, booking)["outstanding_balance"] is None
    change = _body(
        _send(
            banquet,
            f"{_booking_path(booking)}/change-hall",
            {
                "hall_id": str(data.halls[1]),
                "layout_id": None,
                "retain_agreed_rate": True,
                "reason": "Agreed hall move",
            },
        ),
        200,
    )
    assert change["hall_id"] == str(data.halls[1])
    posted = _record(banquet, booking, "123.45", basis=basis)
    assert posted["entry"]["rate_id"] == str(data.rates[0])
    assert posted["entry"]["agreed_rate"] == "991.07"
    assert posted["balance"]["settlement"] == "unpaid"
    assert (
        _send(banquet, f"{_booking_path(booking)}/hall-charge", _reason("500.00")).status_code
        == 409
    )
    assert _assert_reconciles(banquet, booking, 1)["outstanding_balance"] == "123.45"


def test_advance_partial_full_discount_due_date_and_history(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _inventory(banquet)
    booking = _create(banquet, _request(data, 60, 120, state=BookingState.PROVISIONAL))
    path = _booking_path(booking)
    cashier = StaffRole.RECEPTIONIST
    advance = _body(_send(banquet, f"{path}/payments", _payment("25000.00"), role=cashier), 201)
    assert advance["balance"]["settlement"] == "unknown"
    assert advance["balance"]["net_received"] == "25000.00"
    assert advance["entry"]["source"] == "manual_record"
    assert advance["entry"]["recorded_by_id"] == str(banquet.actors[cashier])
    assert advance["entry"]["receipt_reference"].startswith("BPR-")
    assert _send(banquet, f"{path}/hall-charge", _reason("80000.00")).status_code == 409
    assert _send(banquet, f"{path}/confirm", {}).status_code == 200
    moved = _body(
        _send(
            banquet,
            f"{path}/reschedule",
            {
                "start_at": _at(72).isoformat(),
                "end_at": _at(130).isoformat(),
                "reason": "Customer agreed",
            },
        ),
        200,
    )
    assert moved["id"] == str(booking)
    assert (
        _send(
            banquet,
            f"{path}/change-hall",
            {
                "hall_id": str(data.halls[1]),
                "layout_id": None,
                "retain_agreed_rate": True,
                "reason": _REASON,
            },
        ).status_code
        == 200
    )
    hall_charge = _record(banquet, booking, "80000.00")
    assert hall_charge["entry"]["rate_id"] == str(data.rates[0])
    assert hall_charge["balance"]["outstanding_balance"] == "55000.00"
    assert hall_charge["balance"]["settlement"] == "partially_paid"
    added = _body(
        _send(
            banquet,
            f"{path}/charges",
            _additional("2500.00") | {"quantity": 4},
        ),
        201,
    )
    assert added["entry"]["amount"] == "10000.00"
    discount = _body(_send(banquet, f"{path}/discounts", _reason("5000.00")), 201)
    assert discount["entry"]["payable_before"] == "90000.00"
    assert discount["entry"]["payable_after"] == "85000.00"
    assert discount["entry"]["approved_by_id"] == str(banquet.actors[StaffRole.MANAGER])
    assert (
        _send(
            banquet, f"{path}/payments", _payment("10000.00") | {"currency_code": "USD"}
        ).status_code
        == 400
    )

    due = _body(
        _send(banquet, f"{path}/due-date", {"due_date": "2000-01-01", "reason": _REASON}), 201
    )
    assert due["balance"]["overdue"] is True
    upi_data = _payment("10000.00", "upi") | {"external_reference": "SYNTHETIC-UPI-1"}
    assert _send(banquet, f"{path}/payments", upi_data, role=cashier).status_code == 201
    assert _send(banquet, f"{path}/payments", upi_data).status_code == 409
    assert _summary(banquet, booking)["outstanding_balance"] == "50000.00"
    assert (
        _send(banquet, f"{path}/payments", _payment("1.00", "card"), role=cashier).status_code
        == 201
    )
    assert (
        _send(banquet, f"{path}/payments", _payment("50000.00", "bank_transfer")).status_code == 409
    )
    final = _body(
        _send(
            banquet,
            f"{path}/payments",
            _payment("49999.00", "bank_transfer"),
            role=cashier,
        ),
        201,
    )
    assert final["balance"]["settlement"] == "paid"
    assert final["balance"]["outstanding_balance"] == "0.00"
    assert final["balance"]["overdue"] is False
    cleared = _body(_send(banquet, f"{path}/due-date", {"due_date": None, "reason": _REASON}), 201)
    assert cleared["balance"]["due_date"] is None and cleared["balance"]["overdue"] is None
    page = _body(banquet.client.get(f"{path}/payments?limit=2&offset=1"), 200)
    assert (len(page["items"]), page["total"], page["offset"]) == (2, 4, 1)
    receipt = _body(banquet.client.get(f"banquet/payments/{advance['entry']['id']}"), 200)
    assert receipt == advance["entry"]
    detail = _body(banquet.client.get(path), 200)
    assert detail["financial_settlement"] == "paid" and detail["status"] == "confirmed"
    _clock(monkeypatch, 90)
    assert _send(banquet, f"{path}/start", {"reason": _REASON}).status_code == 200
    assert _send(banquet, f"{path}/complete", {"reason": _REASON}).status_code == 200
    assert _body(banquet.client.get(path), 200)["financial_settlement"] == "paid"
    assert _assert_reconciles(banquet, booking, 9)["net_received"] == "85000.00"
    with banquet.factory() as db:
        assert db.scalar(select(func.count()).select_from(Payment)) == 0


def test_refunds_reversals_cancellation_and_credit_are_distinct(banquet: BanquetFixture) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    path = _booking_path(booking)
    _record(banquet, booking)
    first = _body(_send(banquet, f"{path}/payments", _payment("55.00")), 201)["entry"]
    second = _body(_send(banquet, f"{path}/payments", _payment("45.00")), 201)["entry"]
    assert _send(banquet, f"{path}/cancel", {"reason": "Synthetic cancellation"}).status_code == 200
    assert _send(banquet, f"{path}/payments", _payment("10.00")).status_code == 409
    assert _send(banquet, f"{path}/charges", _additional()).status_code == 409
    assert _summary(banquet, booking)["net_received"] == "100.00"

    first_path, second_path = f"banquet/payments/{first['id']}", f"banquet/payments/{second['id']}"
    refund_payload = _payment("30.00") | {"reason": _REASON}
    assert (
        _send(banquet, f"{first_path}/refund", refund_payload | {"status": "pending"}).status_code
        == 422
    )
    assert _summary(banquet, booking)["refunds"] == "0.00"
    assert (
        _send(
            banquet, f"{first_path}/refund", refund_payload, role=StaffRole.RECEPTIONIST
        ).status_code
        == 403
    )
    refunded = _body(
        _send(banquet, f"{first_path}/refund", refund_payload, key="refund-retry"), 201
    )
    assert (
        _body(_send(banquet, f"{first_path}/refund", refund_payload, key="refund-retry"), 201)
        == refunded
    )
    assert refunded["balance"]["refunds"] == "30.00"
    assert _send(banquet, f"{first_path}/reverse", {"reason": _REASON}).status_code == 409
    assert (
        _send(banquet, f"{first_path}/refund", refund_payload | {"amount": "26.00"}).status_code
        == 409
    )
    reversed_payment = _body(_send(banquet, f"{second_path}/reverse", {"reason": _REASON}), 201)
    assert reversed_payment["balance"]["reversals"] == "45.00"
    assert reversed_payment["balance"]["net_received"] == "25.00"
    assert _send(banquet, f"{second_path}/reverse", {"reason": _REASON}).status_code == 409
    assert _send(banquet, f"{second_path}/refund", refund_payload).status_code == 409
    assert _body(banquet.client.get(first_path), 200) == first
    assert _body(banquet.client.get(second_path), 200) == second
    assert _assert_reconciles(banquet, booking, 5)["outstanding_balance"] == "75.00"

    draft = _create(banquet, _request(_inventory(banquet), 60, 120, state=BookingState.PROVISIONAL))
    assert _send(banquet, f"{_booking_path(draft)}/payments", _payment("2.50")).status_code == 201
    assert _send(banquet, f"{_booking_path(draft)}/confirm", {}).status_code == 200
    credit = _record(banquet, draft, "0.00")["balance"]
    assert credit["settlement"] == "overpaid"
    assert credit["outstanding_balance"] == "-2.50" and credit["customer_credit"] == "2.50"
    _assert_reconciles(banquet, draft, 2)


def test_schedule_and_explicit_financial_change_commit_or_roll_back_together(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    path = _booking_path(booking)
    _record(banquet, booking)
    operation = {"end_at": _at(130).isoformat(), "reason": "Agreed extra time"}
    invalid = operation | {"financial_change": _additional() | {"currency_code": "USD"}}
    assert _send(banquet, f"{path}/extend", invalid, key="extension").status_code == 400
    with banquet.factory() as db:
        stored = db.get(BanquetBooking, booking)
        assert stored is not None and stored.end_at == _at(120)
    valid = operation | {"financial_change": _additional()}
    for _ in range(2):
        extended = _body(_send(banquet, f"{path}/extend", valid, key="extension"), 200)
        assert extended["financial_settlement"] == "unpaid"
    assert _assert_reconciles(banquet, booking, 2)["net_payable"] == "110.00"
    _clock(monkeypatch, 65)
    assert _send(banquet, f"{path}/start", {"reason": _REASON}).status_code == 200
    _clock(monkeypatch, 122)
    completed = _body(_send(banquet, f"{path}/complete", {"reason": _REASON}), 200)
    result = _body(banquet.client.get(path), 200)
    for response in (completed, result):
        assert response["status"] == "completed"
        assert response["financial_settlement"] == "unpaid"
    assert _assert_reconciles(banquet, booking, 2)["outstanding_balance"] == "110.00"
    with banquet.factory() as db:
        action = db.scalar(
            select(AuditLog).filter_by(
                target_type=FINANCIAL_AUDIT_TARGET,
                target_id=str(booking),
                action="banquet.financial.booking_completed",
            )
        )
        assert action is not None and action.new_values is not None
        assert action.new_values["balance"]["outstanding_balance"] == "110.00"


def _race(
    banquet: BanquetFixture,
    first: Callable[[], Response],
    second: Callable[[], Response],
) -> list[Response]:
    """Synchronize live requests at their booking lock on independently checked-out sessions."""
    engine = banquet.factory.kw["bind"]
    assert isinstance(engine, Engine)
    barrier = Barrier(2, timeout=60)
    backend_pids: set[int] = set()

    def before_execute(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "FROM banquet_bookings" in statement and "FOR UPDATE" in statement:
            backend_pids.add(connection.connection.driver_connection.info.backend_pid)
            barrier.wait()

    event.listen(engine, "before_cursor_execute", before_execute)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(first), executor.submit(second)]
            results = [future.result(timeout=120) for future in futures]
    finally:
        event.remove(engine, "before_cursor_execute", before_execute)
    assert len(backend_pids) == 2
    return results


def test_concurrent_identical_receipts_create_one_account_receipt_and_audit(
    banquet: BanquetFixture,
) -> None:
    booking = _create(
        banquet, _request(_inventory(banquet), 60, 120, state=BookingState.PROVISIONAL)
    )
    path = f"{_booking_path(booking)}/payments"
    payload = _payment("25.00")
    key = uuid.uuid4().hex

    def record() -> Response:
        return _send(banquet, path, payload, key=key, role=StaffRole.RECEPTIONIST)

    a, b = _race(banquet, record, record)
    assert _body(a, 201) == _body(b, 201)
    assert (
        _send(
            banquet, path, payload | {"amount": "24.99"}, key=key, role=StaffRole.RECEPTIONIST
        ).status_code
        == 409
    )
    with banquet.factory() as db:
        idem = db.scalars(select(IdempotencyRecord).filter_by(key=key)).all()
        assert len(idem) == 1 and idem[0].response_body["entry"]["id"] == a.json()["entry"]["id"]
        assert (
            len(db.scalars(select(BanquetFinancialAccount).filter_by(booking_id=booking)).all())
            == 1
        )
    assert _assert_reconciles(banquet, booking, 1)["net_received"] == "25.00"


@pytest.mark.parametrize(
    "operations", [("refund", "refund"), ("reverse", "reverse"), ("refund", "reverse")]
)
def test_concurrent_receipt_offsets_are_bound_to_available_funds(
    banquet: BanquetFixture,
    operations: tuple[str, str],
) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    _record(banquet, booking)
    receipt = _body(_send(banquet, f"{_booking_path(booking)}/payments", _payment("100.00")), 201)
    path = f"banquet/payments/{receipt['entry']['id']}"

    def offset(kind: str) -> Response:
        payload = {"reason": _REASON}
        if kind == "refund":
            return _send(banquet, f"{path}/refund", _payment("60.00") | payload)
        return _send(banquet, f"{path}/reverse", payload)

    results = _race(banquet, lambda: offset(operations[0]), lambda: offset(operations[1]))
    assert sorted(result.status_code for result in results) == [201, 409]
    winner = next(_body(result, 201) for result in results if result.status_code == 201)
    assert _assert_reconciles(banquet, booking, 3) == winner["balance"]
    assert Decimal(winner["balance"]["net_received"]) in (Decimal("40.00"), Decimal("0.00"))


@pytest.mark.parametrize("operation", ["discounts", "adjustments", "payments"])
def test_concurrent_financial_consumption_and_valid_receipts(
    banquet: BanquetFixture,
    operation: str,
) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    hall = _record(banquet, booking)["entry"]
    path = f"{_booking_path(booking)}/{operation}"
    payload = _reason("60.00")
    successful = [201, 409]
    expected = "40.00"
    if operation == "adjustments":
        payload = _reason("-60.00") | {"related_id": hall["id"]}
    elif operation == "payments":
        payload = _payment("50.00")
        successful = [201, 201]
        expected = "0.00"

    def post() -> Response:
        return _send(banquet, path, payload)

    replies = _race(banquet, post, post)
    assert sorted(reply.status_code for reply in replies) == successful
    assert (
        _assert_reconciles(banquet, booking, 1 + successful.count(201))["outstanding_balance"]
        == expected
    )


@pytest.mark.parametrize("action", ["cancel", "complete"])
def test_receipt_races_with_booking_lifecycle(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    _record(banquet, booking)
    path = _booking_path(booking)
    if action == "complete":
        _clock(monkeypatch, 65)
        assert _send(banquet, f"{path}/start", {"reason": _REASON}).status_code == 200

    lifecycle, payment = _race(
        banquet,
        lambda: _send(banquet, f"{path}/{action}", {"reason": _REASON}),
        lambda: _send(banquet, f"{path}/payments", _payment("100.00")),
    )
    state = "cancelled" if action == "cancel" else "completed"
    assert _body(lifecycle, 200)["status"] == state
    if action == "complete":
        assert payment.status_code == 201
    else:
        assert payment.status_code in (201, 409)
    accepted = payment.status_code == 201
    balance = _assert_reconciles(banquet, booking, 1 + int(accepted))
    assert balance["outstanding_balance"] == ("0.00" if accepted else "100.00")
    with banquet.factory() as db:
        audit = db.scalar(
            select(AuditLog).filter_by(
                target_type=FINANCIAL_AUDIT_TARGET,
                target_id=str(booking),
                action=f"banquet.financial.booking_{state}",
            )
        )
        assert audit is not None and audit.new_values is not None
        assert audit.new_values["balance"]["outstanding_balance"] in ("0.00", "100.00")
        if not accepted:
            assert audit.new_values["balance"]["net_received"] == "0.00"
        stored = db.get(BanquetBooking, booking)
        assert stored is not None and stored.status == state


@pytest.mark.parametrize("action", ["payment", "refund", "reversal"])
def test_audit_failure_rolls_back_ledger_and_idempotency(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    path = f"{_booking_path(booking)}/payments"
    payload = _payment("100.00")
    before_entries = 0
    if action != "payment":
        receipt = _body(_send(banquet, path, payload), 201)["entry"]
        path = f"banquet/payments/{receipt['id']}/{'refund' if action == 'refund' else 'reverse'}"
        payload = (_payment("30.00") if action == "refund" else {}) | {"reason": _REASON}
        before_entries = 1
    before = _summary(banquet, booking)
    key = uuid.uuid4().hex

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("Synthetic financial audit failure")

    with monkeypatch.context() as isolated:
        isolated.setattr(financials, "record_audit", fail)
        assert _send(banquet, path, payload, key=key).status_code == 500
    with banquet.factory() as db:
        assert not db.scalar(select(IdempotencyRecord.id).filter_by(key=key))
        if action == "payment":
            assert not db.scalar(select(BanquetFinancialAccount.id).filter_by(booking_id=booking))
    assert _assert_reconciles(banquet, booking, before_entries) == before
    assert _send(banquet, path, payload, key=key).status_code == 201
    _assert_reconciles(banquet, booking, before_entries + 1)


def test_database_guards_relationships_and_reconciliation_detects_missing_evidence(
    banquet: BanquetFixture,
) -> None:
    booking = _create(banquet, _request(_inventory(banquet), 60, 120))
    path = _booking_path(booking)
    _record(banquet, booking)
    receipt = _body(_send(banquet, f"{path}/payments", _payment("10.00")), 201)["entry"]
    for statement in (
        "UPDATE banquet_financial_entries SET amount = amount",
        "DELETE FROM banquet_financial_entries",
        "UPDATE banquet_financial_accounts SET currency_code = currency_code",
        "DELETE FROM banquet_financial_accounts",
        "TRUNCATE banquet_financial_accounts, banquet_financial_entries",
    ):
        with pytest.raises(DBAPIError) as raised, banquet.owner.begin() as connection:
            connection.execute(text(statement))
        assert getattr(raised.value.orig, "sqlstate", None) == "42501"

    entry_id = uuid.UUID(receipt["id"])
    with pytest.raises(IntegrityError) as bad_refund, banquet.factory() as db, unit_of_work(db):
        original = db.get(BanquetFinancialEntry, entry_id)
        assert original is not None
        db.add(
            BanquetFinancialEntry(
                account_id=original.account_id,
                currency_code=original.currency_code,
                amount=Decimal("10.01"),
                kind=EntryKind.REFUND,
                method=original.method,
                occurred_at=utc_now(),
                recorded_at=utc_now(),
                recorded_by_id=original.recorded_by_id,
                approved_by_id=original.recorded_by_id,
                reason=_REASON,
                related_id=original.id,
                related_kind=EntryKind.PAYMENT,
            )
        )
        db.flush()
    original_error = bad_refund.value.orig
    assert isinstance(original_error, CheckViolation)
    assert original_error.diag.constraint_name == "ck_banquet_financial_receipt_offset"
    _assert_reconciles(banquet, booking, 2)

    # An out-of-band insert tests the reporting guarantee without disabling database guards.
    with banquet.factory() as db, unit_of_work(db):
        original = db.get(BanquetFinancialEntry, entry_id)
        assert original is not None
        db.add(
            BanquetFinancialEntry(
                account_id=original.account_id,
                currency_code=original.currency_code,
                amount=Decimal("1.00"),
                kind=EntryKind.REFUND,
                method=original.method,
                occurred_at=utc_now(),
                recorded_at=utc_now(),
                recorded_by_id=original.recorded_by_id,
                approved_by_id=original.recorded_by_id,
                reason=_REASON,
                related_id=original.id,
                related_kind=EntryKind.PAYMENT,
            )
        )
    report = _body(banquet.client.get(f"{path}/reconciliation"), 200)
    assert report["reconciled"] is False
    assert [issue["code"] for issue in report["issues"]] == ["audit_evidence_mismatch"]
    assert report["balance"]["refunds"] == "1.00"
