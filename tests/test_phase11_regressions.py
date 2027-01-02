"""Independent regressions for configuration, HTTP failures and money boundaries."""

import io
import logging
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import DbSession, get_current_actor
from stayeasy.core.config import Settings
from stayeasy.core.constants import OperationalState, StaffRole
from stayeasy.core.database import DatabaseManager, get_db
from stayeasy.core.exceptions import BadRequestError, ForbiddenError, UnauthorizedError
from stayeasy.core.logging import RedactingTextFormatter
from stayeasy.db_models import Base
from stayeasy.main import create_app
from stayeasy.modules.accounts import router as account_routes
from stayeasy.modules.accounts import service as account_service
from stayeasy.modules.accounts.models import StaffUser
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import StaffUserUpdate
from stayeasy.modules.accounts.service import (
    resolve_session_account,
    to_staff_response,
    update_staff_user,
)
from stayeasy.modules.bookings.rules import compute_expected_stay_amount
from stayeasy.modules.dashboard.service import get_dashboard_overview
from stayeasy.modules.hotel.models import Room
from stayeasy.modules.payments.schemas import PaymentEntryCreate


def test_current_profile_uses_the_authenticated_account_snapshot(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = StaffUser(
        id=uuid.uuid4(),
        email="staff@example.invalid",
        full_name="Synthetic Staff",
        role=StaffRole.RECEPTIONIST,
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    resolve = MagicMock(return_value=(uuid.uuid4(), to_staff_response(account)))
    monkeypatch.setattr(account_routes, "resolve_session_account", resolve)
    second_lookup = MagicMock(side_effect=AssertionError("Account was already loaded"))
    monkeypatch.setattr(account_routes, "get_staff_user", second_lookup)

    app = create_app(test_settings)
    app.dependency_overrides[get_db] = override_db_dependency
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/me").status_code == 401
        response = client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer synthetic-test-token"}
        )

    assert response.status_code == 200
    assert response.json()["id"] == str(account.id)
    assert response.json()["roles"] == ["receptionist"]
    resolve.assert_called_once()
    second_lookup.assert_not_called()


def test_session_lookup_does_not_send_credentials_or_expand_a_row_per_permission() -> None:
    db = MagicMock(spec=Session)
    result = db.execute.return_value
    result.one_or_none.return_value = None
    result.unique.return_value.one_or_none.return_value = None

    with pytest.raises(UnauthorizedError):
        resolve_session_account(db, "fixture-token")

    db.execute.assert_called_once()
    statement = str(db.execute.call_args.args[0])
    assert "password_hash" not in statement
    assert "LEFT OUTER JOIN" not in statement


def test_staff_update_uses_the_locked_account_for_its_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = StaffUser(
        id=uuid.uuid4(),
        email="staff@example.invalid",
        full_name="Original Name",
        role=StaffRole.RECEPTIONIST,
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    lookup = MagicMock(return_value=account)
    monkeypatch.setattr(account_service, "get_staff_user", lookup)
    db = MagicMock(spec=Session)

    response = update_staff_user(
        db,
        user_id=account.id,
        payload=StaffUserUpdate(full_name="Updated Name"),
        actor=make_actor(StaffRole.ADMIN),
    )

    assert response.full_name == "Updated Name"
    lookup.assert_called_once()
    db.commit.assert_called_once_with()


@pytest.mark.parametrize("reject", [False, True])
def test_database_session_closes_before_http_response(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch, reject: bool
) -> None:
    session = MagicMock(spec=Session)
    manager = DatabaseManager(test_settings)
    monkeypatch.setattr(manager, "get_session_factory", lambda: lambda: session)
    app = create_app(test_settings, database_manager=manager)
    released: list[bool] = []

    @app.get("/_test/session-lifetime")
    def use_session(db: DbSession) -> dict[str, bool]:
        assert db is session
        if reject:
            raise BadRequestError("Synthetic rejected operation.")
        return {"ok": True}

    class ObserveResponse:
        def __init__(self, wrapped: ASGIApp) -> None:
            self.wrapped = wrapped

        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            async def inspect_send(message: Message) -> None:
                if message["type"] == "http.response.start":
                    released.append(session.close.called)
                await send(message)

            await self.wrapped(scope, receive, inspect_send)

    with TestClient(ObserveResponse(app)) as client:
        response = client.get("/_test/session-lifetime")

    assert response.status_code == (400 if reject else 200)
    assert released == [True]
    session.close.assert_called_once()
    assert session.rollback.call_count == int(reject)


def test_middleware_logs_route_templates(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(test_settings)
    paths: list[object] = []

    @app.get("/checks/{reference}")
    def check(reference: str) -> dict[str, bool]:
        return {"found": bool(reference)}

    def capture(_message: str, *, extra: dict[str, object]) -> None:
        paths.append(extra["path"])

    monkeypatch.setattr("stayeasy.core.middleware.logger.info", capture)
    with TestClient(app) as client:
        assert client.get("/checks/sample-reference").status_code == 200
        assert client.get("/missing-reference").status_code == 404
        assert client.get(f"/api/v1/rooms/{uuid.uuid4()}").status_code == 401
    assert paths[:2] == ["/checks/{reference}", "<unmatched>"]
    assert isinstance(paths[2], str) and paths[2].endswith("/rooms/{room_id}")


def test_orm_metadata_defines_each_index_once() -> None:
    for table in Base.metadata.tables.values():
        names = [index.name for index in table.indexes]
        assert len(names) == len(set(names)), table.name


def test_unhandled_error_preserves_correlation_id(test_settings: Settings) -> None:
    app = create_app(test_settings)

    @app.get("/_test/unexpected")
    def fail() -> None:
        raise RuntimeError("fixture-only private detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/unexpected", headers={"X-Correlation-ID": "audit-11"})
    assert response.status_code == 500
    assert response.headers["X-Correlation-ID"] == "audit-11"
    assert response.json()["error"]["correlation_id"] == "audit-11"
    assert "fixture-only private detail" not in response.text


def test_request_session_uses_application_database_manager(test_settings: Settings) -> None:
    manager = DatabaseManager(test_settings)
    expected_session = Session()
    app = create_app(test_settings, database_manager=manager)

    @app.get("/_test/session")
    def session_identity(session: Session = Depends(get_db)) -> dict[str, bool]:
        return {"same": session is expected_session}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(manager, "get_session_factory", lambda: lambda: expected_session)
        with TestClient(app) as client:
            response = client.get("/_test/session")
    assert response.status_code == 200
    assert response.json() == {"same": True}


@pytest.mark.parametrize("value", ["10000000000.00", "1e1000"])
def test_payment_rejects_numbers_outside_database_precision(value: str) -> None:
    with pytest.raises(ValidationError):
        PaymentEntryCreate.model_validate({"method": "cash", "amount": value})


def test_payment_accepts_exact_upper_bound() -> None:
    payment = PaymentEntryCreate.model_validate({"method": "cash", "amount": "9999999999.99"})
    assert payment.amount == Decimal("9999999999.99")


def test_offline_upgrade_emits_all_revisions_and_rbac_backfill() -> None:
    output = io.StringIO()
    config = Config("alembic.ini", output_buffer=output)
    command.upgrade(config, "head", sql=True)
    ddl = output.getvalue()
    assert "ex_room_allocations_no_active_overlap" in ddl
    assert "uq_stay_room_assignments_active_room" in ddl
    assert "INSERT INTO staff_roles" in ddl
    assert "reports.collections.read" in ddl
    assert "0008_phase10_reporting" in ddl
    assert "0009_phase11_ledger_audit_guard" in ddl
    assert "0013_banquet_financials" in ddl
    assert "banquet.payments.record" in ddl
    assert ddl.count("CREATE TRIGGER protect_append_only_records") == 6
    assert "ON admin_bootstrap_state FOR EACH STATEMENT" in ddl
    assert ddl.rstrip().endswith("COMMIT;")


def test_computed_accommodation_charge_must_fit_storage() -> None:
    with pytest.raises(BadRequestError) as exc:
        compute_expected_stay_amount(
            nightly_rate=Decimal("5000000000.00"),
            check_in_date=date(2027, 1, 1),
            check_out_date=date(2027, 1, 3),
        )
    assert exc.value.code == "money_out_of_range"


def test_occupancy_report_requires_its_granular_permission(test_settings: Settings) -> None:
    app = create_app(test_settings)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: make_actor(
        StaffRole.MANAGER, denied_permissions={Permission.REPORTS_OCCUPANCY_READ}
    )
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/reports/occupancy",
            params={"from_date": "2027-01-01", "to_date": "2027-01-02"},
        )
    assert response.status_code == 403
    assert response.json()["error"]["details"]["missing_permissions"] == ["reports.occupancy.read"]


def test_staff_profile_updates_require_administrator_role_even_with_grant() -> None:
    actor = make_actor(StaffRole.RECEPTIONIST, extra_permissions={Permission.STAFF_UPDATE})
    with Session() as session, pytest.raises(ForbiddenError):
        update_staff_user(
            session,
            user_id=uuid.uuid4(),
            payload=StaffUserUpdate(full_name="Synthetic Employee"),
            actor=actor,
        )


def test_plain_log_formatter_redacts_credential_text() -> None:
    formatter = RedactingTextFormatter("%(message)s")
    record = logging.LogRecord("audit", logging.INFO, "", 0, "token=synthetic-value", (), None)
    assert formatter.format(record) == "token=[REDACTED]"


def test_guest_booking_history_requires_dedicated_permission(test_settings: Settings) -> None:
    app = create_app(test_settings)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: make_actor(StaffRole.RECEPTIONIST)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/guests/{uuid.uuid4()}/bookings")
    assert response.status_code == 403
    assert response.json()["error"]["details"]["missing_permissions"] == ["guests.history.read"]


def test_dashboard_room_display_buckets_are_disjoint(test_settings: Settings) -> None:
    rooms = [
        Room(id=uuid.uuid4(), is_active=True, operational_state=condition)
        for condition in (
            OperationalState.READY,
            OperationalState.MAINTENANCE,
            OperationalState.CLEANING,
            OperationalState.MAINTENANCE,
            OperationalState.READY,
        )
    ]
    db = MagicMock(spec=Session)
    db.scalar.return_value = None
    db.execute.return_value.first.return_value = None
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: rooms),
        SimpleNamespace(all=lambda: [rooms[0].id]),
        SimpleNamespace(all=lambda: [rooms[0].id, rooms[1].id]),
    ]
    report = get_dashboard_overview(
        db,
        settings=test_settings,
        actor=make_actor(StaffRole.RECEPTIONIST),
        target_date=date(2027, 1, 1),
    )
    assert (
        report.occupied_rooms,
        report.reserved_not_occupied_rooms,
        report.cleaning_rooms,
        report.maintenance_rooms,
        report.available_today_rooms,
    ) == (1, 1, 1, 1, 1)
    assert report.active_rooms == 5
    assert report.financial_summary is None
