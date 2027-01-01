"""Phase 04 unit, API, OpenAPI, and security tests for Auth, RBAC, and Staff."""

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.conftest import make_actor

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.exceptions import (
    ForbiddenError,
    TooManyRequestsError,
)
from stayeasy.core.security import (
    hash_identifier,
    hash_opaque_token,
    hash_password,
    validate_password_policy,
    verify_and_check_rehash,
    verify_dummy_password,
)
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import (
    PROVISIONAL_ROLE_PERMISSIONS,
    Permission,
)
from stayeasy.modules.accounts.schemas import LoginRequest, StaffUserResponse
from stayeasy.modules.accounts.service import (
    _ensure_no_self_privilege_change,
    _require_account_administrator,
    _require_staff_roles,
)
from stayeasy.modules.accounts.throttling import compute_retry_after_seconds
from stayeasy.modules.audit.service import sanitize_audit_payload


def test_argon2id_hashing_rehashing_and_legacy_scrypt_upgrade() -> None:
    pw = "correct horse battery staple 99"
    h1 = hash_password(pw, time_cost=1, memory_cost_kib=8192, parallelism=1)
    assert h1.startswith("$argon2id$")

    # Matches current parameters -> no rehash needed
    ok, needs_rehash = verify_and_check_rehash(
        pw, h1, time_cost=1, memory_cost_kib=8192, parallelism=1
    )
    assert ok is True
    assert needs_rehash is False

    # Upgraded parameters -> triggers automatic rehash
    ok_up, needs_rehash_up = verify_and_check_rehash(
        pw, h1, time_cost=2, memory_cost_kib=16384, parallelism=1
    )
    assert ok_up is True
    assert needs_rehash_up is True

    # Legacy Phase 01 scrypt hash verifies and ALWAYS flags for Argon2id upgrade
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=64)
    legacy_hash = (
        f"scrypt${2**14}$8$1$"
        f"{base64.urlsafe_b64encode(salt).decode('ascii')}$"
        f"{base64.urlsafe_b64encode(digest).decode('ascii')}"
    )
    ok_leg, rehash_leg = verify_and_check_rehash(pw, legacy_hash)
    assert ok_leg is True
    assert rehash_leg is True

    # Dummy timing guard executes cleanly without raising
    verify_dummy_password("unknown-user-password")


def test_password_policy_and_oversized_input_rejected() -> None:
    validate_password_policy("Strong Passphrase For Hotel 2026!", email="admin@hotel.example")

    with pytest.raises(ValueError, match="empty"):
        validate_password_policy("   ")
    with pytest.raises(ValueError, match="at least 12"):
        validate_password_policy("Short1!a")
    with pytest.raises(ValueError, match="not exceed 256"):
        validate_password_policy("A" * 257)
    with pytest.raises(ValueError, match="repetitive"):
        validate_password_policy("aaaaaaaaaaaa")
    with pytest.raises(ValueError, match="email username"):
        validate_password_policy("receptionist-2026-pw", email="receptionist@hotel.example")

    with pytest.raises(ValueError):
        LoginRequest(email="user@hotel.example", password="x" * 257)


def test_token_and_identifier_hashing_and_response_schema_hygiene() -> None:
    assert hash_opaque_token("raw-bearer-token") != "raw-bearer-token"
    assert len(hash_opaque_token("raw-bearer-token")) == 64
    assert hash_identifier("Admin@Hotel.COM") == hash_identifier("  admin@hotel.com ")
    assert "password_hash" not in StaffUserResponse.model_fields
    assert "password" not in StaffUserResponse.model_fields


def test_rbac_baseline_least_privilege_matrix() -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    # Receptionist restrictions
    for denied in (
        Permission.STAFF_READ,
        Permission.STAFF_CREATE,
        Permission.ROLES_MANAGE,
        Permission.AUDIT_READ,
        Permission.REPORTS_READ,
        Permission.PAYMENTS_REFUND,
        Permission.GUESTS_READ_SENSITIVE,
    ):
        assert denied not in rec

    # Manager restrictions (cannot manage admin accounts, roles, or password resets)
    for denied in (
        Permission.STAFF_CREATE,
        Permission.STAFF_DEACTIVATE,
        Permission.STAFF_RESET_PASSWORD,
        Permission.ROLES_MANAGE,
        Permission.HOTEL_MANAGE,
    ):
        assert denied not in mgr
    assert Permission.REPORTS_READ in mgr
    assert Permission.AUDIT_READ in mgr

    # Admin holds complete catalog
    assert adm == frozenset(Permission)


def test_self_privilege_change_and_escalation_guards() -> None:
    mgr = make_actor(StaffRole.MANAGER)
    adm = make_actor(StaffRole.ADMIN)

    with pytest.raises(ForbiddenError) as exc_self:
        _ensure_no_self_privilege_change(actor=adm, target_user_id=adm.user_id)
    assert exc_self.value.code == "self_privilege_modification_forbidden"

    _ensure_no_self_privilege_change(actor=adm, target_user_id=uuid.uuid4())

    with pytest.raises(ForbiddenError) as exc_esc:
        _require_account_administrator(mgr, Permission.STAFF_CREATE)
    assert exc_esc.value.code == "administrator_role_required"

    _require_account_administrator(adm, Permission.STAFF_CREATE)
    with pytest.raises(ForbiddenError, match="reserved for terminal"):
        _require_staff_roles([StaffRole.ADMIN])
    _require_staff_roles([StaffRole.MANAGER])


def test_throttle_retry_after_and_429_handler(test_settings: Settings) -> None:
    now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
    assert compute_retry_after_seconds(now=now, throttled_until=now + timedelta(seconds=61.2)) == 62

    app: FastAPI = create_app(test_settings)

    @app.get("/_test/throttle")
    def _throttled() -> None:
        raise TooManyRequestsError(
            "Too many attempts.",
            retry_after_seconds=90,
            code="login_throttled",
        )

    with TestClient(app) as client:
        resp = client.get("/_test/throttle")
        assert resp.status_code == 429
        assert resp.headers["Retry-After"] == "90"
        assert resp.json()["error"]["code"] == "login_throttled"


def test_audit_redacts_phase04_auth_secrets() -> None:
    redacted = sanitize_audit_payload(
        {
            "current_password": "old-secret-password",
            "new_password": "new-secret-password",
            "password_hash": "$argon2id$secret",
            "authorization": "Bearer secret-token",
            "access_token": "tok-secret",
            "cookie": "session=abc",
            "safe_action": "auth.password_changed",
        }
    )
    assert redacted is not None
    for key in (
        "current_password",
        "new_password",
        "password_hash",
        "authorization",
        "access_token",
        "cookie",
    ):
        assert redacted[key] == "[REDACTED]"
    assert redacted["safe_action"] == "auth.password_changed"


def test_openapi_exposes_phase04_auth_rbac_routes_and_bearer(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        doc = client.get("/openapi.json").json()
    paths = set(doc["paths"].keys())
    expected = {
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/auth/change-password",
        "/api/v1/staff",
        "/api/v1/staff/{staff_id}",
        "/api/v1/staff/{staff_id}/activate",
        "/api/v1/staff/{staff_id}/deactivate",
        "/api/v1/staff/{staff_id}/reset-password",
        "/api/v1/staff/{staff_id}/revoke-sessions",
        "/api/v1/staff/{staff_id}/roles",
        "/api/v1/staff/{staff_id}/permissions",
        "/api/v1/roles",
        "/api/v1/permissions",
        "/api/v1/roles/{role_code}/permissions",
    }
    assert not (expected - paths), f"Missing Phase 04 routes: {sorted(expected - paths)}"
    schemes = doc.get("components", {}).get("securitySchemes", {})
    assert "HTTPBearer" in schemes
    for path in ("/staff", "/staff/{staff_id}", "/roles", "/permissions"):
        access = doc["paths"]["/api/v1" + path]["get"]["x-stayeasy-access"]
        assert access["authentication"] == "bearer"
        assert access["default_roles"] == ["admin"]
    schemas = doc["components"]["schemas"]
    assert schemas["StaffUserUpdate"]["additionalProperties"] is False
    assert set(schemas["StaffUserUpdate"]["properties"]) == {"full_name"}
    assert schemas["PasswordResetRequest"]["properties"]["new_password"]["writeOnly"] is True
    assert "effective_permissions" not in schemas["StaffAccountResponse"]["properties"]
    assert "effective_permissions" in schemas["StaffUserResponse"]["properties"]
