"""Security primitives and role/permission enforcement tests."""

from fastapi.testclient import TestClient
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.core.security import (
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    mask_identifier,
    verify_password,
)
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import Permission, compute_effective_permissions


def test_scrypt_password_hashing_and_verification() -> None:
    hash_a = hash_password("StrongPass!1234")
    hash_b = hash_password("StrongPass!1234")
    assert hash_a != hash_b  # random salt
    assert hash_a.startswith("$argon2id$")
    assert verify_password("StrongPass!1234", hash_a) is True
    assert verify_password("WrongPass!1234", hash_a) is False
    assert verify_password("StrongPass!1234", "invalid$hash") is False
    assert verify_password("", hash_a) is False


def test_opaque_token_hashing_and_identifier_masking() -> None:
    t1 = generate_opaque_token()
    t2 = generate_opaque_token()
    assert t1 != t2
    assert len(hash_opaque_token(t1)) == 64
    assert hash_opaque_token(t1) != t1

    assert mask_identifier("ABCD12345678") == "********5678"
    assert mask_identifier("1234") == "****"
    assert mask_identifier("  ") == ""
    assert mask_identifier(None) is None


def test_effective_permissions_with_overrides() -> None:
    rec = compute_effective_permissions(StaffRole.RECEPTIONIST)
    assert Permission.BOOKINGS_CREATE in rec
    assert Permission.PAYMENTS_REFUND not in rec
    assert Permission.REPORTS_READ not in rec
    assert Permission.GUESTS_READ_SENSITIVE not in rec

    rec_with_override = compute_effective_permissions(
        StaffRole.RECEPTIONIST,
        granted={Permission.PAYMENTS_REFUND},
        denied={Permission.BOOKINGS_CANCEL},
    )
    assert Permission.PAYMENTS_REFUND in rec_with_override
    assert Permission.BOOKINGS_CANCEL not in rec_with_override

    admin = compute_effective_permissions(StaffRole.ADMIN)
    assert admin == frozenset(Permission)


def test_endpoint_authorization_enforced(test_settings: Settings) -> None:
    app = create_app(test_settings)
    app.dependency_overrides[get_db] = override_db_dependency

    # Unauthenticated request -> 401
    with TestClient(app) as client:
        unauth = client.get("/api/v1/reports/pending-balances")
        assert unauth.status_code == 401
        assert unauth.json()["error"]["code"] == "authentication_required"

    # Receptionist calling admin/manager endpoints -> 403
    receptionist = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_current_actor] = lambda: receptionist
    with TestClient(app) as client:
        for path, expected_code in (
            ("/api/v1/reports/pending-balances", "insufficient_permissions"),
            ("/api/v1/audit-logs", "insufficient_permissions"),
            ("/api/v1/staff", "insufficient_role"),
        ):
            resp = client.get(path)
            assert resp.status_code == 403, f"Expected 403 for {path}, got {resp.status_code}"
            assert resp.json()["error"]["code"] == expected_code
