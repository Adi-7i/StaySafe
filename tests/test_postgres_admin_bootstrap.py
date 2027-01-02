"""Isolated PostgreSQL bootstrap, transaction, migration, and API acceptance tests."""

import getpass
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from tests.postgres_schema import (
    APP_DATABASE_URL,
    MIGRATION_DATABASE_URL,
    SchemaConnections,
    isolated_postgres,
    run_isolated_migration_sql,
)
from tests.test_b08_migrations import _config

from stayeasy import cli
from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import DatabaseManager, get_db, unit_of_work
from stayeasy.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)
from stayeasy.core.security import (
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    verify_and_check_rehash,
    verify_password,
)
from stayeasy.core.time import utc_now
from stayeasy.main import create_app
from stayeasy.modules.accounts import recovery, service
from stayeasy.modules.accounts.bootstrap import (
    BOOTSTRAP_ACTION,
    BootstrapCompatibilityError,
    bootstrap_initial_admin,
    check_initial_admin_available,
)
from stayeasy.modules.accounts.bootstrap_target import (
    BOOTSTRAP_REVISION,
    BootstrapPrivilegeError,
    BootstrapTargetError,
    configured_database,
    verify_bootstrap_target,
)
from stayeasy.modules.accounts.models import (
    AdminBootstrapState,
    Role,
    StaffPermissionOverride,
    StaffRoleAssignment,
    StaffSession,
    StaffUser,
)
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.guests.models import Guest

pytestmark = pytest.mark.postgres
_PRE_BOOTSTRAP = "0014_banquet_reporting"
_PASSWORD = "Fictional Cedar Hangar 42!"
_RECOVERY_PASSWORD = "Fictional Recovery Juniper 86!"
_STAFF_PASSWORD = "Synthetic First Shift Larch 46!"


@pytest.fixture(scope="module")
def pristine() -> Iterator[SchemaConnections]:
    assert APP_DATABASE_URL is not None
    with isolated_postgres(APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL) as fixture:
        yield fixture


@pytest.fixture
def isolated() -> Iterator[SchemaConnections]:
    assert APP_DATABASE_URL is not None
    with isolated_postgres(APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL) as fixture:
        yield fixture


@pytest.fixture
def config() -> Settings:
    return Settings(
        env="test",
        database_url=APP_DATABASE_URL,
        log_json=False,
        argon2_memory_cost_kib=8192,
        argon2_time_cost=1,
        argon2_parallelism=1,
    )


def _bootstrap(
    engine: Engine, settings: Settings, *, email: str = "initial@example.invalid"
) -> uuid.UUID:
    with Session(engine) as db:
        return bootstrap_initial_admin(
            db,
            email=email,
            full_name="Synthetic hotel administrator",
            password=_PASSWORD,
            settings=settings,
        )


def _counts(engine: Engine) -> tuple[int, int, int, int]:
    with engine.connect() as conn:
        result = conn.execute(
            text(
                "SELECT (SELECT count(*) FROM staff_users), (SELECT count(*) FROM staff_roles), "
                "(SELECT count(*) FROM admin_bootstrap_state), "
                "(SELECT count(*) FROM audit_logs WHERE action=:action)"
            ),
            {"action": BOOTSTRAP_ACTION},
        ).one()
    return tuple(result)


def _seed_staff(
    db: Session,
    *,
    email: str,
    assigned_role: StaffRole,
    active: bool = True,
    disabled: bool = False,
    legacy_only: bool = False,
) -> StaffUser:
    user = StaffUser(
        email=email,
        full_name="Synthetic existing staff",
        role=assigned_role,
        is_active=active,
        deactivated_at=utc_now() if disabled else None,
        password_hash=hash_password(_PASSWORD, time_cost=1, memory_cost_kib=8192, parallelism=1),
    )
    db.add(user)
    db.flush()
    if not legacy_only:
        role = db.scalars(select(Role).where(Role.code == assigned_role)).one()
        db.add(StaffRoleAssignment(staff_user_id=user.id, role_id=role.id, assigned_at=utc_now()))
        db.flush()
    return user


def _client(settings: Settings, bind: Engine) -> TestClient:
    app = create_app(settings)

    def database() -> Iterator[Session]:
        with Session(bind, autoflush=False, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = database
    return TestClient(app, base_url="http://testserver/api/v1/")


def _login(client: TestClient, email: str, password: str = _PASSWORD) -> dict[str, str]:
    hit = client.post("auth/login", json={"email": email, "password": password})
    assert hit.status_code == 200
    return {"Authorization": "Bearer " + hit.json()["access_token"]}


def _staff_payload(email: str, role: str = "receptionist") -> dict[str, str]:
    return {
        "email": email,
        "full_name": "Synthetic Reception",
        "password": _STAFF_PASSWORD,
        "role": role,
    }


def test_concurrent_session_issuance_revocation_and_staff_status(
    isolated: SchemaConnections, config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = isolated.runtime
    _bootstrap(engine, config)
    email = "revocation-boundary@example.invalid"
    issued, allow_commit = Event(), Event()

    def audit_after_issue(*args: Any, **kwargs: Any) -> AuditLog:
        result = record_audit(*args, **kwargs)
        if kwargs.get("action") == "auth.login_succeeded" and not issued.is_set():
            issued.set()
            assert allow_commit.wait(timeout=65)
        return result

    with _client(config, engine) as client, ThreadPoolExecutor(max_workers=2) as pool:
        admin = _login(client, "initial@example.invalid")
        created = client.post("staff", headers=admin, json=_staff_payload(email))
        assert created.status_code == 201
        user_id = created.json()["id"]
        target = f"staff/{user_id}"
        monkeypatch.setattr(service, "record_audit", audit_after_issue)
        login = pool.submit(_login, client, email, _STAFF_PASSWORD)
        try:
            assert issued.wait(timeout=65)
            revoke = pool.submit(client.post, f"{target}/revoke-sessions", headers=admin)
        finally:
            allow_commit.set()
        assert revoke.result(timeout=65).json() == {"sessions_revoked": 1}
        assert client.get("auth/me", headers=login.result(timeout=65)).status_code == 401
        fresh = _login(client, email, _STAFF_PASSWORD)
        gate = Barrier(2)

        def deactivate() -> bool:
            gate.wait(timeout=65)
            result = client.post(f"{target}/deactivate", headers=admin)
            assert result.status_code == 200
            return bool(result.json()["is_active"])

        transitions = [pool.submit(deactivate), pool.submit(deactivate)]
        assert [transition.result(timeout=65) for transition in transitions] == [False, False]
        assert client.get("auth/me", headers=fresh).status_code == 401
    with Session(engine) as db:
        deactivation = db.scalars(
            select(AuditLog).where(
                AuditLog.action == "staff.deactivated",
                AuditLog.target_id == user_id,
            )
        ).one()
        assert (
            deactivation.new_values is not None and deactivation.new_values["sessions_revoked"] == 1
        )


def test_staff_lifecycle_filters_access_and_revokes_prior_credentials(
    isolated: SchemaConnections, config: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    engine = isolated.runtime
    admin_id = _bootstrap(engine, config)
    email = "lifecycle@example.invalid"
    with _client(config, engine) as client:
        admin = _login(client, "initial@example.invalid")
        hotel = client.put(
            "hotel",
            headers=admin,
            json={"name": "Synthetic Lifecycle Hotel", "code": "LC", "timezone": "Asia/Kolkata"},
        )
        assert hotel.status_code == 200
        assert client.get("staff").status_code == 401
        made = client.post("staff", headers=admin, json=_staff_payload(email, "manager"))
        assert made.status_code == 201
        staff_id = made.json()["id"]
        item = f"staff/{staff_id}"
        second = client.post("staff", headers=admin, json=_staff_payload("other@example.invalid"))
        assert second.status_code == 201
        second_id = second.json()["id"]
        assert set(made.json()) == {
            "id",
            "email",
            "full_name",
            "role",
            "roles",
            "is_active",
            "created_at",
            "updated_at",
        }
        assert (
            client.post("staff", headers=admin, json=_staff_payload(email.upper())).json()["error"][
                "code"
            ]
            == "duplicate_email"
        )
        assert (
            client.post(
                "staff", headers=admin, json=_staff_payload(" @example.invalid")
            ).status_code
            == 422
        )
        for position, expected in enumerate(sorted([staff_id, second_id])):
            result = client.get(
                "staff", headers=admin, params={"q": "thetic Rec", "limit": 1, "offset": position}
            )
            assert result.status_code == 200 and result.json()["total"] == 2
            assert result.json()["items"][0]["id"] == expected
        assert client.get("staff", headers=admin, params={"q": "%"}).json()["total"] == 0

        manager = _login(client, email, _STAFF_PASSWORD)
        receptionist = _login(client, "other@example.invalid", _STAFF_PASSWORD)
        for headers in (manager, receptionist):
            for method, endpoint, body in (
                ("GET", "staff", None),
                ("GET", item, None),
                ("GET", f"staff/{uuid.uuid4()}", None),
                ("GET", "roles", None),
                ("GET", "permissions", None),
                ("POST", "staff", _staff_payload("forbidden@example.invalid")),
                ("PATCH", item, {"full_name": "Injected"}),
                ("POST", f"{item}/activate", None),
                ("POST", f"{item}/deactivate", None),
                ("POST", f"{item}/reset-password", {"new_password": _RECOVERY_PASSWORD}),
                ("POST", f"{item}/revoke-sessions", None),
                ("PUT", f"{item}/roles", {"roles": ["manager"]}),
            ):
                assert (
                    client.request(method, endpoint, headers=headers, json=body).status_code == 403
                )
        account_audit = client.get(
            "audit-logs", headers=manager, params={"target_type": "staff_user"}
        )
        assert account_audit.status_code == 200 and account_audit.json()["total"] == 0
        assert (
            client.get("audit-logs", headers=admin, params={"target_id": staff_id}).json()["total"]
            >= 2
        )
        assert client.get(f"staff/{uuid.uuid4()}", headers=admin).status_code == 404
        for field in (
            "role",
            "is_active",
            "password_hash",
            "property_id",
            "last_login_at",
            "email",
        ):
            invalid = client.patch(
                item, headers=admin, json={"full_name": "Allowed name", field: "injected"}
            )
            assert invalid.status_code == 422
        update = client.patch(item, headers=admin, json={"full_name": "  Synthetic Renamed  "})
        assert update.status_code == 200 and update.json()["full_name"] == "Synthetic Renamed"
        assert update.json()["id"] == staff_id and update.json()["role"] == "manager"
        assert client.post(f"staff/{admin_id}/deactivate", headers=admin).status_code == 403
        assert (
            client.put(
                "roles/admin/permissions", headers=admin, json={"permissions": []}
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"staff/{admin_id}/permissions",
                headers=admin,
                json={"permission": Permission.ROLES_MANAGE, "effect": "deny"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                "roles/receptionist/permissions",
                headers=admin,
                json={
                    "permissions": [Permission.PAYMENTS_REFUND],
                },
            ).status_code
            == 403
        )

        with Session(engine) as db, unit_of_work(db):
            db.add(
                StaffPermissionOverride(
                    staff_user_id=uuid.UUID(staff_id),
                    permission=Permission.PAYMENTS_REFUND,
                    effect="allow",
                )
            )
        assert (
            client.put(
                f"{item}/permissions",
                headers=admin,
                json={
                    "permission": Permission.PAYMENTS_REFUND,
                    "effect": "deny",
                },
            ).status_code
            == 200
        )
        assert (
            Permission.PAYMENTS_REFUND
            not in client.get("auth/me", headers=manager).json()["effective_permissions"]
        )
        assert (
            client.put(
                f"{item}/permissions",
                headers=admin,
                json={
                    "permission": Permission.PAYMENTS_REFUND,
                    "effect": "allow",
                },
            ).status_code
            == 200
        )
        down = client.put(f"{item}/roles", headers=admin, json={"roles": ["receptionist"]})
        assert down.status_code == 200 and down.json()["roles"] == ["receptionist"]
        assert client.get("auth/me", headers=manager).status_code == 401
        after_demotion = _login(client, email, _STAFF_PASSWORD)
        assert (
            Permission.PAYMENTS_REFUND
            not in client.get("auth/me", headers=after_demotion).json()["effective_permissions"]
        )
        assert client.get("audit-logs", headers=after_demotion).status_code == 403
        assert (
            client.put(
                f"{item}/permissions",
                headers=admin,
                json={
                    "permission": Permission.PAYMENTS_REFUND,
                    "effect": "allow",
                },
            ).status_code
            == 403
        )
        assert (
            client.put(f"{item}/roles", headers=admin, json={"roles": ["manager"]}).status_code
            == 200
        )
        assert client.get("auth/me", headers=after_demotion).status_code == 401
        live = _login(client, email, _STAFF_PASSWORD)
        guest = client.post(
            "guests", headers=live, json={"full_name": "Synthetic Historical Guest"}
        )
        assert guest.status_code == 201
        guest_id = uuid.UUID(guest.json()["guest"]["id"])
        for _ in range(2):
            assert client.post(f"{item}/deactivate", headers=admin).json()["is_active"] is False
        filtered = client.get(
            "staff", headers=admin, params={"is_active": "false", "role": "manager"}
        )
        assert [row["id"] for row in filtered.json()["items"]] == [staff_id]
        assert (
            client.post(
                "auth/login", json={"email": email, "password": _STAFF_PASSWORD}
            ).status_code
            == 401
        )
        protected = [
            ("GET", "staff"),
            ("GET", "rooms"),
            ("GET", "guests"),
            ("GET", "reservations"),
            ("POST", f"reservations/{uuid.uuid4()}/check-in"),
            ("POST", f"stays/{uuid.uuid4()}/check-out"),
            ("POST", f"stays/{uuid.uuid4()}/transfer-room"),
            ("POST", f"reservations/{uuid.uuid4()}/payments"),
            ("POST", f"payments/{uuid.uuid4()}/refund"),
            ("POST", f"payments/{uuid.uuid4()}/reverse"),
            ("GET", "banquet/halls"),
            ("GET", "banquet/bookings"),
            ("POST", f"banquet/bookings/{uuid.uuid4()}/complete"),
            ("POST", f"banquet/bookings/{uuid.uuid4()}/payments"),
            ("GET", "banquet/calendar"),
            ("POST", "banquet/search"),
            ("GET", "dashboard/combined"),
            ("GET", "banquet/reports/outstanding-balances"),
            ("GET", "audit-logs"),
        ]
        for method, endpoint in protected:
            assert client.request(method, endpoint, headers=live).status_code == 401, endpoint
        assert client.get("/health/live").status_code == 200
        for _ in range(2):
            assert client.post(f"{item}/activate", headers=admin).json()["is_active"] is True
        for revoked in (manager, after_demotion, live):
            assert client.get("auth/me", headers=revoked).status_code == 401
        new_session = _login(client, email, _STAFF_PASSWORD)
        unchanged = client.post(
            f"{item}/reset-password", headers=admin, json={"new_password": _STAFF_PASSWORD}
        )
        assert (
            unchanged.status_code == 400
            and unchanged.json()["error"]["code"] == "password_unchanged"
        )
        assert client.get("auth/me", headers=new_session).status_code == 200
        reset = client.post(
            f"{item}/reset-password",
            headers=admin,
            json={
                "new_password": _RECOVERY_PASSWORD,
            },
        )
        assert reset.status_code == 200 and reset.json() == {"sessions_revoked": 1}
        assert client.get("auth/me", headers=new_session).status_code == 401
        assert (
            client.post(
                "auth/login", json={"email": email, "password": _STAFF_PASSWORD}
            ).status_code
            == 401
        )
        assert (
            client.get("auth/me", headers=_login(client, email, _RECOVERY_PASSWORD)).status_code
            == 200
        )

        change = {"current_password": _PASSWORD, "new_password": _RECOVERY_PASSWORD}
        assert (
            client.post(
                "auth/change-password", headers=admin, json=change | {"staff_id": staff_id}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "auth/change-password", headers=admin, json=change | {"current_password": "wrong"}
            ).status_code
            == 401
        )
        assert client.post("auth/change-password", headers=admin, json=change).status_code == 200
        assert client.get("auth/me", headers=admin).status_code == 401
        _login(client, "initial@example.invalid", _RECOVERY_PASSWORD)
    with Session(engine) as db:
        existing_guest = db.get(Guest, guest_id)
        assert existing_guest is not None and existing_guest.created_by_id == uuid.UUID(staff_id)
        events = db.scalars(select(AuditLog).where(AuditLog.target_id == staff_id)).all()
        assert sum(row.action == "staff.deactivated" for row in events) == 1
        assert sum(row.action == "staff.activated" for row in events) == 1
        assert sum(row.action == "rbac.staff_roles_updated" for row in events) == 2
        resets = [row for row in events if row.action == "auth.password_reset"]
        assert len(resets) == 1 and resets[0].actor_id == admin_id and resets[0].correlation_id
        for secret in (_STAFF_PASSWORD, _RECOVERY_PASSWORD):
            assert secret not in str([row.new_values for row in events]) + caplog.text + reset.text


def test_concurrent_staff_creation_normalizes_and_commits_one_identity(
    isolated: SchemaConnections, config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = isolated.runtime
    _bootstrap(engine, config)
    gate = Barrier(2)
    original = service._create_staff_identity

    def synchronize(*args: Any, **kwargs: Any) -> StaffUser:
        gate.wait(timeout=45)
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "_create_staff_identity", synchronize)
    with _client(config, engine) as client, ThreadPoolExecutor(max_workers=2) as pool:
        admin = _login(client, "initial@example.invalid")

        def create(email: str) -> int:
            return int(client.post("staff", headers=admin, json=_staff_payload(email)).status_code)

        statuses = list(
            pool.map(
                create, ("different-shift@example.invalid", " DIFFERENT-SHIFT@example.invalid ")
            )
        )
    assert sorted(statuses) == [201, 409]
    with Session(engine) as db:
        user = db.scalars(
            select(StaffUser).where(StaffUser.email == "different-shift@example.invalid")
        ).one()
        assert len(user.role_assignments) == 1
        assert db.scalar(
            select(AuditLog.id).where(
                AuditLog.action == "staff.created", AuditLog.target_id == str(user.id)
            )
        )


def test_staff_transaction_failures_preserve_accounts_credentials_and_audit(
    isolated: SchemaConnections, config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = isolated.runtime
    _bootstrap(engine, config)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic staff write failure")

    email = "rollback@example.invalid"
    with _client(config, engine) as client:
        admin = _login(client, "initial@example.invalid")
        for hook in ("_hash_with_settings", "_sync_staff_roles", "record_audit"):
            with (
                monkeypatch.context() as patch,
                pytest.raises(RuntimeError, match="synthetic staff"),
            ):
                patch.setattr(service, hook, fail)
                client.post("staff", headers=admin, json=_staff_payload(email))
            with Session(engine) as db:
                assert db.scalar(select(StaffUser.id).where(StaffUser.email == email)) is None
                assert (
                    db.scalar(select(AuditLog.id).where(AuditLog.action == "staff.created")) is None
                )
        created = client.post("staff", headers=admin, json=_staff_payload(email))
        assert created.status_code == 201
        staff_id = created.json()["id"]
        item = f"staff/{staff_id}"
        token = _login(client, email, _STAFF_PASSWORD)
        for method, endpoint, payload, hook in (
            ("PUT", f"{item}/roles", {"roles": ["manager"]}, "record_audit"),
            ("POST", f"{item}/deactivate", None, "_revoke_all_user_sessions"),
            ("POST", f"{item}/deactivate", None, "record_audit"),
            (
                "POST",
                f"{item}/reset-password",
                {"new_password": _RECOVERY_PASSWORD},
                "_hash_with_settings",
            ),
            (
                "POST",
                f"{item}/reset-password",
                {"new_password": _RECOVERY_PASSWORD},
                "_revoke_all_user_sessions",
            ),
            (
                "POST",
                f"{item}/reset-password",
                {"new_password": _RECOVERY_PASSWORD},
                "record_audit",
            ),
        ):
            with (
                monkeypatch.context() as patch,
                pytest.raises(RuntimeError, match="synthetic staff"),
            ):
                patch.setattr(service, hook, fail)
                client.request(method, endpoint, headers=admin, json=payload)
            account = client.get(item, headers=admin).json()
            assert account["role"] == "receptionist" and account["is_active"] is True
            assert client.get("auth/me", headers=token).status_code == 200
        _login(client, email, _STAFF_PASSWORD)
    with Session(engine) as db:
        count = db.scalars(select(AuditLog.action).where(AuditLog.target_id == staff_id)).all()
        assert set(count) == {"staff.created", "auth.login_succeeded"}


@pytest.mark.parametrize("operation", ["deactivate", "reset-password"])
def test_concurrent_login_cannot_cross_staff_credential_or_deactivation_boundary(
    isolated: SchemaConnections, config: Settings, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    engine = isolated.runtime
    _bootstrap(engine, config)
    ready, release = Event(), Event()
    email = "racing-login@example.invalid"

    def pause(*args: Any, **kwargs: Any) -> tuple[bool, bool]:
        result = verify_and_check_rehash(*args, **kwargs)
        ready.set()
        assert release.wait(timeout=65)
        return result

    with _client(config, engine) as client, ThreadPoolExecutor(max_workers=1) as pool:
        admin = _login(client, "initial@example.invalid")
        result = client.post("staff", headers=admin, json=_staff_payload(email))
        assert result.status_code == 201
        item = f"staff/{result.json()['id']}"
        existing = _login(client, email, _STAFF_PASSWORD)
        with monkeypatch.context() as patch:
            patch.setattr(service, "verify_and_check_rehash", pause)
            login = pool.submit(
                client.post, "auth/login", json={"email": email, "password": _STAFF_PASSWORD}
            )
            try:
                assert ready.wait(timeout=65)
                changed = client.post(
                    f"{item}/{operation}",
                    headers=admin,
                    json={"new_password": _RECOVERY_PASSWORD}
                    if operation == "reset-password"
                    else None,
                )
                assert changed.status_code == 200
            finally:
                release.set()
            assert login.result(timeout=65).status_code == 401
        assert client.get("auth/me", headers=existing).status_code == 401
        if operation == "reset-password":
            _login(client, email, _RECOVERY_PASSWORD)
        else:
            assert client.post(f"{item}/activate", headers=admin).status_code == 200
            assert client.get("auth/me", headers=existing).status_code == 401
            _login(client, email, _STAFF_PASSWORD)


def test_concurrent_staff_role_changes_and_protected_requests(
    isolated: SchemaConnections, config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = isolated.runtime
    _bootstrap(engine, config)
    ready, release = Event(), Event()
    email = "racing-roles@example.invalid"

    def pause(*args: Any, **kwargs: Any) -> AuditLog:
        row = record_audit(*args, **kwargs)
        if kwargs.get("action") == "rbac.staff_roles_updated" and not ready.is_set():
            ready.set()
            assert release.wait(timeout=65)
        return row

    with _client(config, engine) as client, ThreadPoolExecutor(max_workers=2) as pool:
        admin = _login(client, "initial@example.invalid")
        result = client.post("staff", headers=admin, json=_staff_payload(email, "manager"))
        assert result.status_code == 201
        user_id = result.json()["id"]
        item = f"staff/{user_id}"
        manager = _login(client, email, _STAFF_PASSWORD)
        monkeypatch.setattr(service, "record_audit", pause)
        try:
            down = pool.submit(
                client.put, f"{item}/roles", headers=admin, json={"roles": ["receptionist"]}
            )
            assert ready.wait(timeout=65)
            assert client.get("audit-logs", headers=manager).status_code == 200
            up = pool.submit(
                client.put, f"{item}/roles", headers=admin, json={"roles": ["manager"]}
            )
        finally:
            release.set()
        assert down.result(timeout=65).status_code == up.result(timeout=65).status_code == 200
        assert client.get("audit-logs", headers=manager).status_code == 401
        current = _login(client, email, _STAFF_PASSWORD)
        assert client.get("auth/me", headers=current).json()["roles"] == ["manager"]
        assert client.get("audit-logs", headers=current).status_code == 200
    with Session(engine) as db:
        user = db.get(StaffUser, uuid.UUID(user_id))
        assert user is not None and user.role == StaffRole.MANAGER
        assert [row.role.code for row in user.role_assignments] == [StaffRole.MANAGER]
        rows = db.scalars(
            select(AuditLog).where(
                AuditLog.action == "rbac.staff_roles_updated",
                AuditLog.target_id == user_id,
            )
        ).all()
        assert len(rows) == 2


def test_terminal_recovery_revokes_sessions_and_preserves_identity(
    isolated: SchemaConnections,
    config: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = isolated.runtime
    user_id = _bootstrap(runtime, config)
    email = "initial@example.invalid"
    with _client(config, runtime) as client:
        before = [_login(client, email), _login(client, email)]

        class FixtureManager(DatabaseManager):
            def get_session_factory(self) -> sessionmaker[Session]:
                return sessionmaker(runtime, autoflush=False, expire_on_commit=False)

        with Session(runtime) as db:
            monkeypatch.setattr(
                cli, "APPLICATION_SCHEMA", db.scalar(text("SELECT current_schema()"))
            )
            original = db.get(StaffUser, user_id)
            assert original is not None
            original_hash, original_name = original.password_hash, original.full_name
        monkeypatch.setattr(cli, "Settings", lambda: config)
        monkeypatch.setattr(cli, "DatabaseManager", lambda _: FixtureManager(config))
        monkeypatch.setattr(cli, "_has_terminal", lambda: True)
        replies = iter([str(user_id), "yes"])
        monkeypatch.setattr("builtins.input", lambda _: next(replies))
        monkeypatch.setattr(getpass, "getpass", lambda _: _RECOVERY_PASSWORD)
        assert cli.main(["admin", "reset-password"]) == cli.Exit.SUCCESS
        output = capsys.readouterr()
        assert str(user_id) in output.out and "Sessions revoked: 2" in output.out
        assert all(
            secret not in output.out + output.err
            for secret in (email, original_name, original_hash, _RECOVERY_PASSWORD)
        )
        for token in before:
            assert client.get("auth/me", headers=token).status_code == 401
        assert (
            client.post("auth/login", json={"email": email, "password": _PASSWORD}).status_code
            == 401
        )
        _login(client, email, _RECOVERY_PASSWORD)
        assert client.post("auth/admin/reset-password", json={}).status_code == 404
        assert client.post("auth/reset-password", json={}).status_code == 404
    with Session(runtime) as db:
        user = db.get(StaffUser, user_id)
        assert user is not None and user.full_name == original_name
        assert user.email == email and user.role == StaffRole.ADMIN and user.is_active
        assert user.password_hash.startswith("$argon2id$") and user.password_hash != original_hash
        audit = db.scalars(
            select(AuditLog).where(AuditLog.action == recovery.RECOVERY_ACTION)
        ).one()
        assert audit.actor_id is None and audit.target_id == str(user_id) and audit.correlation_id
        assert audit.new_values is not None
        assert audit.new_values["sessions_revoked"] == 2
        assert audit.new_values["source"] == "terminal_cli"
        assert _RECOVERY_PASSWORD not in str(audit.new_values)
    assert _counts(runtime) == (1, 1, 1, 1)


def test_recovery_selector_rejects_unsafe_targets_and_preserves_disabled_status(
    isolated: SchemaConnections, config: Settings
) -> None:
    runtime = isolated.runtime
    with (
        Session(runtime) as db,
        pytest.raises(ConflictError, match="initialization evidence is missing"),
    ):
        recovery.preview_admin_recovery(db, "missing@example.invalid")
    user_id = _bootstrap(runtime, config)
    with Session(runtime) as db, unit_of_work(db):
        manager = _seed_staff(db, email="manager@example.invalid", assigned_role=StaffRole.MANAGER)
        duplicate = _seed_staff(
            db, email="INITIAL@example.invalid", assigned_role=StaffRole.RECEPTIONIST
        )
        original = db.get(StaffUser, user_id)
        assert original is not None
        original.is_active = False
        timestamp = utc_now()
        original.deactivated_at = timestamp
        manager_id, duplicate_id = manager.id, duplicate.id
    with Session(runtime) as db:
        for identifier in (str(manager_id), str(duplicate_id)):
            with pytest.raises(ForbiddenError):
                recovery.preview_admin_recovery(db, identifier)
        with pytest.raises(BadRequestError, match="multiple"):
            recovery.preview_admin_recovery(db, " initial@EXAMPLE.invalid ")
        with pytest.raises(BadRequestError, match="valid login"):
            recovery.preview_admin_recovery(db, "invalid-account")
        target = recovery.preview_admin_recovery(db, str(user_id))
        assert not target.is_active and target.all_administrators_inactive
        assert (
            recovery.recover_admin_password(
                db, target=target, password=_RECOVERY_PASSWORD, settings=config
            )
            == 0
        )
        original = db.get(StaffUser, user_id)
        assert original is not None and not original.is_active
        assert original.deactivated_at == timestamp
    with _client(config, runtime) as client:
        login = client.post(
            "auth/login", json={"email": "initial@example.invalid", "password": _RECOVERY_PASSWORD}
        )
        assert login.status_code == 401


@pytest.mark.parametrize("failure", ["credential", "revocation", "audit", "commit"])
def test_recovery_rolls_back_credential_sessions_and_evidence(
    isolated: SchemaConnections, config: Settings, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    runtime = isolated.runtime
    user_id = _bootstrap(runtime, config)
    email = "initial@example.invalid"
    with _client(config, runtime) as client:
        before = _login(client, email)
        with Session(runtime) as db:
            target = recovery.preview_admin_recovery(db, email)
            initial = db.get(StaffUser, user_id)
            assert initial is not None
            initial_changed_at = initial.password_changed_at

        def fail(*_args: object, **_kwargs: object) -> None:
            raise RuntimeError("synthetic transaction failure")

        with Session(runtime) as db, monkeypatch.context() as patch:
            if failure == "credential":
                patch.setattr(service, "_hash_with_settings", fail)
            elif failure == "revocation":
                patch.setattr(service, "_revoke_all_user_sessions", fail)
            elif failure == "audit":
                patch.setattr(recovery, "record_audit", fail)
            else:
                event.listen(db, "before_commit", fail, once=True)
            with pytest.raises(RuntimeError, match="synthetic"):
                recovery.recover_admin_password(
                    db, target=target, password=_RECOVERY_PASSWORD, settings=config
                )
        assert client.get("auth/me", headers=before).status_code == 200
        _login(client, email)
    with Session(runtime) as db:
        current = db.get(StaffUser, user_id)
        assert current is not None and current.password_changed_at == initial_changed_at
        assert verify_password(_PASSWORD, current.password_hash)
        assert (
            db.scalar(select(AuditLog).where(AuditLog.action == recovery.RECOVERY_ACTION)) is None
        )


@pytest.mark.parametrize(
    "login_first", [False, True], ids=["reset-commits-first", "login-commits-first"]
)
def test_concurrent_login_and_admin_recovery_never_leaves_old_session_valid(
    isolated: SchemaConnections,
    config: Settings,
    monkeypatch: pytest.MonkeyPatch,
    login_first: bool,
) -> None:
    runtime = isolated.runtime
    _bootstrap(runtime, config)
    email = "initial@example.invalid"
    ready, release, reset_started = Event(), Event(), Event()

    def pause() -> None:
        ready.set()
        assert release.wait(timeout=45)

    def verify_then_wait(*args: Any, **kwargs: Any) -> tuple[bool, bool]:
        result = verify_and_check_rehash(*args, **kwargs)
        pause()
        return result

    def audit_then_wait(*args: Any, **kwargs: Any) -> AuditLog:
        result = record_audit(*args, **kwargs)
        if kwargs.get("action") == "auth.login_succeeded":
            pause()
        return result

    if login_first:
        monkeypatch.setattr(service, "record_audit", audit_then_wait)
    else:
        monkeypatch.setattr(service, "verify_and_check_rehash", verify_then_wait)

    def login() -> str:
        with Session(runtime) as db:
            return service.authenticate_staff(
                db, email=email, password=_PASSWORD, settings=config
            ).access_token

    with Session(runtime) as db:
        target = recovery.preview_admin_recovery(db, email)

    def reset() -> int:
        with Session(runtime) as db:
            reset_started.set()
            return recovery.recover_admin_password(
                db, target=target, password=_RECOVERY_PASSWORD, settings=config
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        issuance = executor.submit(login)
        try:
            assert ready.wait(timeout=45)
            recovery_run = executor.submit(reset)
            assert reset_started.wait(timeout=45)
            if not login_first:
                assert recovery_run.result(timeout=45) == 0
        finally:
            release.set()
        if login_first:
            raw_token = issuance.result(timeout=45)
            assert recovery_run.result(timeout=45) == 1
            with Session(runtime) as db, pytest.raises(UnauthorizedError):
                service.resolve_actor_from_token(db, raw_token)
        else:
            with pytest.raises(UnauthorizedError):
                issuance.result(timeout=45)
    with Session(runtime) as db:
        active = db.scalars(select(StaffSession.id).where(StaffSession.revoked_at.is_(None))).all()
        assert not active


def test_competing_recoveries_require_a_new_confirmation(
    isolated: SchemaConnections, config: Settings
) -> None:
    runtime = isolated.runtime
    _bootstrap(runtime, config)
    gate = Barrier(2)

    def reset(password: str) -> str:
        with Session(runtime) as db:
            target = recovery.preview_admin_recovery(db, "initial@example.invalid")
        with Session(runtime) as db:
            gate.wait(timeout=45)
            try:
                recovery.recover_admin_password(
                    db, target=target, password=password, settings=config
                )
            except ConflictError as exc:
                return exc.code
        return "committed"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(reset, [_RECOVERY_PASSWORD, "Other Fictional Glacier 76!"]))
    assert sorted(outcomes) == ["committed", "recovery_target_changed"]
    with Session(runtime) as db:
        assert (
            len(
                db.scalars(
                    select(AuditLog).where(AuditLog.action == recovery.RECOVERY_ACTION)
                ).all()
            )
            == 1
        )


def test_terminal_bootstrap_login_audit_and_repeat(
    isolated: SchemaConnections,
    config: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = isolated.runtime

    class FixtureManager(DatabaseManager):
        def get_session_factory(self) -> sessionmaker[Session]:
            return sessionmaker(runtime, autoflush=False, expire_on_commit=False)

    manager = FixtureManager(config)
    with runtime.connect() as conn:
        target_schema = conn.scalar(text("SELECT current_schema()"))
    monkeypatch.setattr(cli, "APPLICATION_SCHEMA", target_schema)
    monkeypatch.setattr(cli, "Settings", lambda: config)
    monkeypatch.setattr(cli, "DatabaseManager", lambda _: manager)
    monkeypatch.setattr(cli, "_has_terminal", lambda: True)
    replies = iter([" Initial@example.invalid ", " Synthetic Hotel Administrator ", "yes"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(replies))
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: _PASSWORD)

    assert cli.main(["admin", "bootstrap"]) == cli.Exit.SUCCESS
    assert _counts(runtime) == (1, 1, 1, 1)
    with Session(runtime) as db:
        user = db.scalars(select(StaffUser)).one()
        evidence = db.scalars(select(AdminBootstrapState)).one()
        audit = db.scalars(select(AuditLog).where(AuditLog.action == BOOTSTRAP_ACTION)).one()
        original_hash = user.password_hash
        assert user.is_active and user.role == StaffRole.ADMIN
        assert original_hash.startswith("$argon2id$") and verify_password(_PASSWORD, original_hash)
        assert user.role_assignments[0].role.code == StaffRole.ADMIN
        assert evidence.staff_user_id == user.id and evidence.source == "terminal"
        assert audit.target_id == str(user.id) and audit.actor_id is None and audit.correlation_id
        assert audit.new_values is not None
        assert audit.new_values["bootstrap_id"] == str(evidence.id)
        assert audit.new_values["source"] == "terminal_cli"
        assert _PASSWORD not in str(audit.new_values) and original_hash not in str(audit.new_values)
    assert cli.main(["admin", "bootstrap"]) == cli.Exit.INITIALIZED
    output = capsys.readouterr()
    assert "Status: ACTIVE" in output.out
    assert "initialization was already recorded" in output.err
    assert all(value not in output.out + output.err for value in (_PASSWORD, original_hash))

    with _client(config, runtime) as client:
        bad_login = client.post(
            "auth/login", json={"email": "initial@example.invalid", "password": "wrong"}
        )
        assert bad_login.status_code == 401
        headers = _login(client, "INITIAL@example.invalid")
        profile = client.get("auth/me", headers=headers)
        payload = profile.json()
        assert profile.status_code == 200, payload.get("error", {}).get("code")
        me = payload
        assert "admin" in me["roles"] and "staff.create" in me["effective_permissions"]
        assert client.get("rooms", headers=headers).status_code != 401
        assert client.get("banquet/halls", headers=headers).status_code != 401
        assert client.post("auth/bootstrap").status_code == 404
        spec = client.get("http://testserver/openapi.json").json()
        assert all("bootstrap" not in path for path in spec["paths"])
    assert _counts(runtime) == (1, 1, 1, 1)
    with Session(runtime) as db:
        assert db.scalars(select(StaffUser.password_hash)).one() == original_hash
    for statement in (
        "UPDATE admin_bootstrap_state SET source = source",
        "DELETE FROM admin_bootstrap_state",
        "TRUNCATE admin_bootstrap_state",
    ):
        with pytest.raises(DBAPIError) as exc, isolated.owner.begin() as conn:
            conn.exec_driver_sql(statement)
        assert getattr(exc.value.orig, "sqlstate", None) == "42501"
    with pytest.raises(DBAPIError) as duplicate, isolated.owner.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO admin_bootstrap_state (id, source, prior_admin_count) "
            "VALUES (gen_random_uuid(), 'reconciled', 1)"
        )
    assert getattr(duplicate.value.orig, "sqlstate", None) == "23505"


def test_postgresql_concurrent_bootstrap_has_one_winner(
    isolated: SchemaConnections,
    config: Settings,
) -> None:
    ready = Barrier(2, timeout=30)

    def attempt(index: int) -> tuple[str, int]:
        with Session(isolated.runtime) as db:
            backend = db.execute(text("SELECT pg_backend_pid()")).scalar_one()
            ready.wait()
            try:
                bootstrap_initial_admin(
                    db,
                    email=f"racer{index}@example.invalid",
                    full_name="Synthetic concurrent administrator",
                    password=_PASSWORD,
                    settings=config,
                )
            except ConflictError as exc:
                return exc.code, backend
            return "created", backend

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(pool.map(attempt, range(2)))
    assert {result for result, _ in winners} == {"created", "already_initialized"}
    assert len({backend for _, backend in winners}) == 2
    assert _counts(isolated.runtime) == (1, 1, 1, 1)


@pytest.mark.parametrize("stage", ["account", "role", "password", "marker", "audit", "commit"])
def test_bootstrap_rolls_back_every_persistence_stage(
    pristine: SchemaConnections,
    config: Settings,
    stage: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = pristine.runtime
    table = {
        "account": "staff_users",
        "role": "staff_roles",
        "marker": "admin_bootstrap_state",
        "audit": "audit_logs",
    }.get(stage)

    def fail(*_args: object, **_kwargs: object) -> Any:
        raise RuntimeError(f"controlled {stage} failure")

    def after_insert(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if statement.startswith(f"INSERT INTO {table} "):
            fail()

    if stage == "password":
        monkeypatch.setattr(service, "_hash_with_settings", fail)
    elif stage == "commit":
        event.listen(engine, "commit", fail)
    else:
        event.listen(engine, "after_cursor_execute", after_insert)
    try:
        with pytest.raises(RuntimeError, match=f"controlled {stage} failure"):
            _bootstrap(engine, config)
    finally:
        if stage == "commit":
            event.remove(engine, "commit", fail)
        elif stage != "password":
            event.remove(engine, "after_cursor_execute", after_insert)
    assert _counts(engine) == (0, 0, 0, 0)


def test_direct_validation_and_duplicate_identity_leave_no_initialization(
    isolated: SchemaConnections,
    config: Settings,
) -> None:
    with Session(isolated.owner) as db, unit_of_work(db):
        _seed_staff(db, email="EXISTING@example.invalid", assigned_role=StaffRole.RECEPTIONIST)
    with pytest.raises(BadRequestError), Session(isolated.runtime) as db:
        bootstrap_initial_admin(
            db, email="valid@example.invalid", full_name=" ", password=_PASSWORD, settings=config
        )
    with pytest.raises(ConflictError) as duplicate:
        _bootstrap(isolated.runtime, config, email="existing@example.invalid")
    assert duplicate.value.code == "duplicate_email"
    assert _counts(isolated.runtime) == (1, 1, 0, 0)
    with _client(config, isolated.runtime) as client:
        # Legacy mixed case is only used to test duplicate prevention. The regular
        # normalized staff identity remains compatible with the login contract.
        assert client.get("auth/me").status_code == 401


@pytest.mark.parametrize(
    ("active", "disabled", "legacy_only"),
    [(True, False, False), (False, False, False), (False, True, True)],
    ids=["active", "inactive", "disabled-legacy"],
)
def test_unmarked_administrator_refused(
    pristine: SchemaConnections, active: bool, disabled: bool, legacy_only: bool
) -> None:
    with Session(pristine.owner) as db:
        _seed_staff(
            db,
            email="unmarked@example.invalid",
            assigned_role=StaffRole.ADMIN,
            active=active,
            disabled=disabled,
            legacy_only=legacy_only,
        )
        with pytest.raises(ConflictError) as refused:
            check_initial_admin_available(db)
        assert refused.value.code == "initial_admin_exists"
    assert _counts(pristine.owner) == (0, 0, 0, 0)


def test_terminal_marker_without_audit_blocks_fresh_bootstrap(
    pristine: SchemaConnections,
) -> None:
    with Session(pristine.owner) as db:
        user = _seed_staff(
            db,
            email="inconsistent@example.invalid",
            assigned_role=StaffRole.ADMIN,
            active=False,
        )
        db.add(AdminBootstrapState(source="terminal", staff_user_id=user.id))
        db.flush()
        with pytest.raises(ConflictError) as refused:
            check_initial_admin_available(db)
        assert refused.value.code == "bootstrap_state_inconsistent"
    assert _counts(pristine.owner) == (0, 0, 0, 0)


def test_preflight_requires_actual_marker_insert_privilege(pristine: SchemaConnections) -> None:
    with Session(pristine.owner) as db:
        database, schema = db.execute(text("SELECT current_database(), current_schema()")).one()
        db.execute(text("REVOKE INSERT ON admin_bootstrap_state FROM CURRENT_USER"))
        with pytest.raises(BootstrapPrivilegeError):
            verify_bootstrap_target(db, database=database, schema=schema, require_tls=False)
    with Session(pristine.owner) as db:
        assert (
            verify_bootstrap_target(db, database=database, schema=schema, require_tls=False).schema
            == schema
        )


def test_recovery_preflight_requires_updates_without_bootstrap_insert(
    pristine: SchemaConnections,
) -> None:
    with Session(pristine.owner) as db:
        database, schema = db.execute(text("SELECT current_database(), current_schema()")).one()
        db.execute(text("REVOKE INSERT ON admin_bootstrap_state FROM CURRENT_USER"))
        target = verify_bootstrap_target(
            db, database=database, schema=schema, require_tls=False, recovery=True
        )
        assert target.schema == schema
        db.execute(text("REVOKE UPDATE ON staff_sessions FROM CURRENT_USER"))
        with pytest.raises(BootstrapPrivilegeError, match="recovery update grants"):
            verify_bootstrap_target(
                db, database=database, schema=schema, require_tls=False, recovery=True
            )


@pytest.mark.parametrize("state", ["active", "inactive", "disabled", "multiple", "history"])
def test_migration_reconciles_administrator_evidence_and_preserves_staff(
    state: str,
    config: Settings,
) -> None:
    assert APP_DATABASE_URL is not None
    with isolated_postgres(
        APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL, empty=True
    ) as fixture:
        engine = fixture.owner
        with engine.begin() as conn:
            run_isolated_migration_sql(conn, _config(conn), _PRE_BOOTSTRAP)
        with Session(engine, expire_on_commit=False) as db, unit_of_work(db):
            existing = _seed_staff(
                db, email="reception@example.invalid", assigned_role=StaffRole.RECEPTIONIST
            )
            raw_session = generate_opaque_token()
            db.add(
                StaffSession(
                    staff_user_id=existing.id,
                    token_hash=hash_opaque_token(raw_session),
                    created_at=utc_now(),
                    expires_at=utc_now() + timedelta(hours=1),
                )
            )
            if state == "history":
                db.add(
                    AuditLog(
                        actor_id=None,
                        action="auth.bootstrap_admin_created",
                        target_type="staff_user",
                        target_id=uuid.uuid4().hex,
                    )
                )
            else:
                for index in range(2 if state == "multiple" else 1):
                    _seed_staff(
                        db,
                        email=f"legacy-{index}@example.invalid",
                        assigned_role=StaffRole.ADMIN,
                        active=state in {"active", "multiple"},
                        disabled=state == "disabled",
                        legacy_only=state == "disabled",
                    )

        def preserved_rows() -> tuple[object, ...]:
            with engine.connect() as conn:
                return tuple(
                    conn.scalar(
                        text(
                            f"SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)) FROM {table} t"  # noqa: S608
                        )
                    )
                    for table in ("staff_users", "staff_roles", "staff_sessions", "audit_logs")
                )

        before = preserved_rows()
        with Session(engine) as db:
            schema = db.execute(text("SELECT current_schema()")).scalar_one()
            database = configured_database(APP_DATABASE_URL)
            with pytest.raises(BootstrapTargetError):
                verify_bootstrap_target(db, database="unrelated", schema=schema, require_tls=False)
            with pytest.raises(BootstrapCompatibilityError, match=BOOTSTRAP_REVISION):
                verify_bootstrap_target(db, database=database, schema=schema, require_tls=False)

        if state == "active":
            with pytest.raises(DBAPIError) as aborted, engine.begin() as conn:

                @event.listens_for(conn, "before_cursor_execute")
                def fail_reconciliation(
                    _conn: Any, cursor: Any, statement: str, *_args: Any
                ) -> None:
                    if "INSERT INTO admin_bootstrap_state" in statement:
                        cursor.execute("SELECT 1 / 0")

                command.upgrade(_config(conn), BOOTSTRAP_REVISION)
            assert getattr(aborted.value.orig, "sqlstate", None) == "22012"
            with engine.connect() as conn:
                assert (
                    conn.scalar(text("SELECT version_num FROM alembic_version")) == _PRE_BOOTSTRAP
                )
                assert conn.scalar(text("SELECT to_regclass('admin_bootstrap_state')")) is None
            assert preserved_rows() == before

        with engine.begin() as conn:
            command.upgrade(_config(conn), BOOTSTRAP_REVISION)
        assert preserved_rows() == before
        with Session(engine) as db:
            record = db.scalars(select(AdminBootstrapState)).one()
            assert record.source == "reconciled" and record.staff_user_id is None
            assert record.prior_admin_count == (
                0 if state == "history" else 2 if state == "multiple" else 1
            )
            assert record.prior_bootstrap_events == (1 if state == "history" else 0)
            assert db.scalar(select(AuditLog.id).where(AuditLog.action == BOOTSTRAP_ACTION)) is None
            with pytest.raises(ConflictError) as refused:
                check_initial_admin_available(db)
            assert refused.value.code == "already_initialized"
        with _client(config, engine) as client:
            headers = {"Authorization": "Bearer " + raw_session}
            assert client.get("auth/me", headers=headers).status_code == 200
            assert _login(client, "reception@example.invalid")


def test_staff_apis_cannot_assign_administrator_or_take_over_an_admin(
    isolated: SchemaConnections,
    config: Settings,
) -> None:
    engine = isolated.owner
    _bootstrap(engine, config)
    with Session(engine, expire_on_commit=False) as db, unit_of_work(db):
        admin = _seed_staff(
            db,
            email="disabled@example.invalid",
            assigned_role=StaffRole.ADMIN,
            active=False,
            disabled=True,
            legacy_only=True,
        )
        admin_id = admin.id
    with _client(config, isolated.runtime) as client:
        headers = _login(client, "initial@example.invalid")
        base = {
            "email": "manager@example.invalid",
            "full_name": "Synthetic Manager",
            "password": _PASSWORD,
        }
        assert (
            client.post("staff", headers=headers, json=base | {"role": "admin"}).status_code == 403
        )
        assert (
            client.post(
                "staff",
                headers=headers,
                json=base | {"roles": ["manager", "admin"]},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "staff",
                headers=headers,
                json=base | {"role": "admin", "roles": ["manager"]},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "staff",
                headers=headers,
                json=base | {"role": "manager", "is_active": False, "password_hash": "injected"},
            ).status_code
            == 422
        )
        created = client.post("staff", headers=headers, json=base | {"role": "manager"})
        assert created.status_code == 201
        staff = created.json()
        assert staff["is_active"] is True and staff["role"] == "manager"
        assert (
            client.patch(
                f"staff/{staff['id']}", headers=headers, json={"role": "admin"}
            ).status_code
            == 422
        )
        assert (
            client.put(
                f"staff/{staff['id']}/roles",
                headers=headers,
                json={"roles": ["admin"]},
            ).status_code
            == 403
        )
        assert client.post(f"staff/{admin_id}/activate", headers=headers).status_code == 403
        assert (
            client.patch(f"staff/{admin_id}", headers=headers, json={"is_active": True}).status_code
            == 422
        )
        assert (
            client.post(
                f"staff/{admin_id}/reset-password",
                headers=headers,
                json={"new_password": "New synthetic secret 42"},
            ).status_code
            == 403
        )
        for permission in (
            Permission.STAFF_CREATE,
            Permission.ROLES_MANAGE,
            Permission.STAFF_UPDATE,
        ):
            assert (
                client.put(
                    f"staff/{staff['id']}/permissions",
                    headers=headers,
                    json={"permission": permission.value, "effect": "allow"},
                ).status_code
                == 403
            )
        manager = _login(client, "manager@example.invalid")
        assert (
            client.post(
                "staff",
                headers=manager,
                json=base | {"email": "other@example.invalid"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                "roles/manager/permissions",
                headers=manager,
                json={"permissions": [Permission.STAFF_CREATE.value]},
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"staff/{staff['id']}/roles",
                headers=manager,
                json={"roles": ["admin"]},
            ).status_code
            == 403
        )
        email = "front-desk@example.invalid"
        front_desk = client.post(
            "staff", headers=headers, json=base | {"email": email, "role": "receptionist"}
        )
        assert front_desk.status_code == 201
        assert (
            client.put(
                f"staff/{front_desk.json()['id']}/permissions",
                headers=headers,
                json={"permission": Permission.STAFF_CREATE.value, "effect": "allow"},
            ).status_code
            == 403
        )
        with Session(engine) as db, unit_of_work(db):
            db.add(
                StaffPermissionOverride(
                    staff_user_id=uuid.UUID(front_desk.json()["id"]),
                    permission=Permission.STAFF_CREATE,
                    effect="allow",
                )
            )
        assert (
            client.post(
                "staff",
                headers=_login(client, email),
                json=base | {"email": "more@example.invalid"},
            ).status_code
            == 403
        )
    assert _counts(engine) == (4, 3, 1, 1)
