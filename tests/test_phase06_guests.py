"""Phase 06 unit, privacy, duplicate, occupant, RBAC, and OpenAPI tests for Guests."""

import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from stayeasy.core.config import Settings
from stayeasy.core.constants import GuestIdType, IdVerificationStatus, StaffRole
from stayeasy.core.exceptions import BadRequestError
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.guests.rules import (
    OccupantParticipant,
    classify_duplicate_match,
    mask_document_reference,
    normalize_email_address,
    normalize_guest_name,
    normalize_phone_number,
    validate_booking_occupants,
)
from stayeasy.modules.guests.schemas import (
    GuestCreate,
    GuestIdentificationCreate,
    GuestSummaryResponse,
)


def test_contact_normalization_indian_and_international() -> None:
    assert normalize_guest_name("  Asha   Rao  ") == "asha rao"
    assert normalize_phone_number("9876543210") == "+919876543210"
    assert normalize_phone_number("098765 43210") == "+919876543210"
    assert normalize_phone_number("91-98765-43210") == "+919876543210"
    assert normalize_phone_number("+44 20 7946 0958") == "+442079460958"
    assert normalize_phone_number(None) is None
    assert normalize_phone_number("   ") is None
    assert normalize_email_address("  Guest@Example.COM ") == "guest@example.com"
    assert normalize_email_address("") is None

    with pytest.raises(ValueError):
        normalize_phone_number("123")
    with pytest.raises(ValueError):
        normalize_phone_number("abc-def-ghij")
    with pytest.raises(ValueError):
        normalize_email_address("not-an-email")

    # Optional contacts allowed; invalid contacts rejected
    minimal = GuestCreate(full_name="Synthetic Guest")
    assert minimal.phone is None and minimal.email is None
    with pytest.raises(ValidationError):
        GuestCreate(full_name="Synthetic Guest", phone="12")


def test_duplicate_detection_exact_vs_possible() -> None:
    # Exact: same normalized name AND phone
    kind, reasons = classify_duplicate_match(
        target_norm_name="asha rao",
        target_norm_phone="+919876543210",
        target_email=None,
        cand_norm_name="asha rao",
        cand_norm_phone="+919876543210",
        cand_email=None,
    )
    assert kind == "exact" and reasons == ["name", "phone"]

    # Shared family phone with different name -> possible only (never auto-merged)
    kind2, reasons2 = classify_duplicate_match(
        target_norm_name="rohan rao",
        target_norm_phone="+919876543210",
        target_email=None,
        cand_norm_name="asha rao",
        cand_norm_phone="+919876543210",
        cand_email=None,
    )
    assert kind2 == "possible" and reasons2 == ["phone"]

    kind3, reasons3 = classify_duplicate_match(
        target_norm_name="other person",
        target_norm_phone="+919000000001",
        target_email="other@example.com",
        cand_norm_name="asha rao",
        cand_norm_phone="+919876543210",
        cand_email="asha@example.com",
    )
    assert kind3 is None and reasons3 == []


def test_document_masking_and_summary_privacy() -> None:
    assert mask_document_reference("1234 5678 9012") == "********9012"
    assert mask_document_reference("P9876-543") == "****6543"
    with pytest.raises(ValueError):
        mask_document_reference("12")

    ref = GuestIdentificationCreate(
        document_type=GuestIdType.AADHAAR,
        document_reference="1234 5678 9012",
        verification_status=IdVerificationStatus.UNVERIFIED,
    )
    assert ref.document_type == GuestIdType.AADHAAR

    # Standard list/search summary schema must exclude sensitive ID & address fields
    summary_fields = set(GuestSummaryResponse.model_fields.keys())
    assert "id_reference" not in summary_fields
    assert "masked_reference" not in summary_fields
    assert "address" not in summary_fields


def test_occupant_and_room_capacity_validation() -> None:
    g1, g2 = uuid.uuid4(), uuid.uuid4()

    validate_booking_occupants(
        primary_guest_id=g1,
        guest_count=2,
        room_capacity=2,
        occupants=[
            OccupantParticipant(guest_id=g1, full_name="Primary One", is_primary=True),
            OccupantParticipant(guest_id=g2, full_name="Second Two", is_primary=False),
        ],
    )

    with pytest.raises(BadRequestError, match="at least 1"):
        validate_booking_occupants(primary_guest_id=g1, guest_count=0, room_capacity=2)
    with pytest.raises(BadRequestError, match="exceeds room capacity"):
        validate_booking_occupants(primary_guest_id=g1, guest_count=3, room_capacity=2)
    with pytest.raises(BadRequestError, match="Duplicate guest participation"):
        validate_booking_occupants(
            primary_guest_id=g1,
            guest_count=2,
            room_capacity=2,
            occupants=[
                OccupantParticipant(guest_id=g1, full_name="One", is_primary=True),
                OccupantParticipant(guest_id=g1, full_name="One Dup", is_primary=False),
            ],
        )
    with pytest.raises(BadRequestError, match="Only one primary guest"):
        validate_booking_occupants(
            primary_guest_id=g1,
            guest_count=2,
            room_capacity=2,
            occupants=[
                OccupantParticipant(guest_id=g1, full_name="One", is_primary=True),
                OccupantParticipant(guest_id=g2, full_name="Two", is_primary=True),
            ],
        )
    with pytest.raises(BadRequestError, match="match booking primary_guest_id"):
        validate_booking_occupants(
            primary_guest_id=g1,
            guest_count=1,
            room_capacity=2,
            occupants=[OccupantParticipant(guest_id=g2, full_name="Other", is_primary=True)],
        )


def test_phase06_guest_permissions_matrix() -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    assert Permission.GUESTS_CREATE in rec
    assert Permission.GUESTS_UPDATE in rec
    assert Permission.GUESTS_IDENTITY_READ in rec
    assert Permission.GUESTS_IDENTITY_MANAGE in rec
    assert Permission.GUESTS_ARCHIVE not in rec
    assert Permission.GUESTS_REACTIVATE not in rec
    assert Permission.GUESTS_HISTORY_READ not in rec
    assert Permission.GUESTS_READ_SENSITIVE not in rec

    assert Permission.GUESTS_ARCHIVE in mgr
    assert Permission.GUESTS_REACTIVATE in mgr
    assert Permission.GUESTS_HISTORY_READ in mgr
    assert Permission.GUESTS_READ_SENSITIVE in mgr

    for perm in (
        Permission.GUESTS_READ,
        Permission.GUESTS_CREATE,
        Permission.GUESTS_UPDATE,
        Permission.GUESTS_ARCHIVE,
        Permission.GUESTS_REACTIVATE,
        Permission.GUESTS_IDENTITY_READ,
        Permission.GUESTS_IDENTITY_MANAGE,
        Permission.GUESTS_HISTORY_READ,
    ):
        assert perm in adm


def test_openapi_exposes_phase06_routes_and_no_upload_endpoints(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        paths = set(client.get("/openapi.json").json()["paths"].keys())
    expected = {
        "/api/v1/guests",
        "/api/v1/guests/search",
        "/api/v1/guests/{guest_id}",
        "/api/v1/guests/{guest_id}/archive",
        "/api/v1/guests/{guest_id}/reactivate",
        "/api/v1/guests/{guest_id}/identification",
        "/api/v1/guests/{guest_id}/identification/{reference_id}",
    }
    assert not (expected - paths), f"Missing Phase 06 routes: {sorted(expected - paths)}"
    # Explicitly verify no ID document upload endpoints exist
    assert not any("upload" in p.lower() or "scan" in p.lower() for p in paths)
