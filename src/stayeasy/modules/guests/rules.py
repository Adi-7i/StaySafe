"""Pure contact normalization, masking, duplicate matching, and occupant rules."""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from stayeasy.core.exceptions import BadRequestError
from stayeasy.core.security import mask_identifier

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_ALLOWED_RE = re.compile(r"^[0-9+\-\s().]{6,32}$")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_guest_name(name: str) -> str:
    """Collapse whitespace and lowercase for consistent search & duplicate matching."""
    cleaned = _WHITESPACE_RE.sub(" ", name.strip())
    if len(cleaned) < 2:
        raise ValueError("Full name must be at least 2 characters.")
    return cleaned.lower()


def normalize_name_query(text: str) -> str:
    """Normalize a name search fragment. Unlike a stored name, it may be one character."""
    return _WHITESPACE_RE.sub(" ", text.strip()).lower()


def normalize_phone_number(phone: str | None) -> str | None:
    """Validate and normalize Indian and international telephone numbers.

    Returns ``None`` for missing/blank input. Raises ``ValueError`` for invalid
    formats, clearly distinguishing missing from invalid contact information.
    """
    if phone is None:
        return None
    stripped = phone.strip()
    if not stripped:
        return None
    if not _PHONE_ALLOWED_RE.match(stripped):
        raise ValueError("Invalid telephone number format.")

    has_plus = stripped.startswith("+")
    digits = re.sub(r"\D", "", stripped)
    if not (7 <= len(digits) <= 15):
        raise ValueError("Telephone number must contain between 7 and 15 digits.")

    # Normalize standard 10-digit Indian mobile/landline numbers cleanly.
    if not has_plus and len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if not has_plus and len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return f"+91{digits[1:]}"
    if not has_plus and len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    if has_plus:
        return f"+{digits}"
    return digits


def normalize_email_address(email: str | None) -> str | None:
    """Validate and lowercase an optional email address."""
    if email is None:
        return None
    cleaned = email.strip().lower()
    if not cleaned:
        return None
    if len(cleaned) > 255 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Invalid email address format.")
    return cleaned


def mask_document_reference(raw_reference: str) -> str:
    """Normalize and mask an ID document reference so raw numbers are never stored."""
    compact = _WHITESPACE_RE.sub("", raw_reference.strip()).replace("-", "")
    if len(compact) < 4:
        raise ValueError("Identification reference must contain at least 4 characters.")
    if len(compact) > 64:
        raise ValueError("Identification reference must not exceed 64 characters.")
    masked = mask_identifier(compact, visible_tail=4)
    if not masked:
        raise ValueError("Identification reference must not be empty.")
    return masked


def classify_duplicate_match(
    *,
    target_norm_name: str,
    target_norm_phone: str | None,
    target_email: str | None,
    cand_norm_name: str,
    cand_norm_phone: str | None,
    cand_email: str | None,
) -> tuple[Literal["exact", "possible"] | None, list[str]]:
    """Classify candidate duplicate without ever auto-merging profiles."""
    reasons: list[str] = []
    name_match = bool(target_norm_name and target_norm_name == cand_norm_name)
    phone_match = bool(
        target_norm_phone and cand_norm_phone and target_norm_phone == cand_norm_phone
    )
    email_match = bool(target_email and cand_email and target_email == cand_email)

    if name_match:
        reasons.append("name")
    if phone_match:
        reasons.append("phone")
    if email_match:
        reasons.append("email")

    if not reasons:
        return None, []
    if name_match and (phone_match or email_match):
        return "exact", reasons
    return "possible", reasons


@dataclass(frozen=True, slots=True)
class OccupantParticipant:
    """Booking-scoped guest role (never stored permanently on Guest)."""

    guest_id: uuid.UUID | None
    full_name: str
    is_primary: bool


def validate_booking_occupants(
    *,
    primary_guest_id: uuid.UUID,
    guest_count: int,
    room_capacity: int,
    occupants: Sequence[OccupantParticipant] = (),
) -> None:
    """Reusable validation for guest counts, capacity limits, and occupant uniqueness.

    NOTE: Policies for children, infants, extra beds, and occupancy overrides
    remain pending business confirmation and are NOT invented here.
    """
    if guest_count < 1:
        raise BadRequestError("guest_count must be at least 1.", code="invalid_guest_count")
    if room_capacity < 1:
        raise BadRequestError("room_capacity must be at least 1.", code="invalid_room_capacity")
    if guest_count > room_capacity:
        raise BadRequestError(
            f"Declared guest count ({guest_count}) exceeds room capacity ({room_capacity}).",
            code="capacity_exceeded",
        )

    if not occupants:
        return

    if len(occupants) > guest_count:
        raise BadRequestError(
            f"Supplied occupant count ({len(occupants)}) exceeds declared guest_count "
            f"({guest_count}).",
            code="occupant_count_mismatch",
        )

    seen_guest_ids: set[uuid.UUID] = set()
    primary_entries: list[OccupantParticipant] = []
    for occ in occupants:
        if occ.guest_id is not None:
            if occ.guest_id in seen_guest_ids:
                raise BadRequestError(
                    "Duplicate guest participation is not allowed within the same booking.",
                    code="duplicate_occupant",
                )
            seen_guest_ids.add(occ.guest_id)
        if occ.is_primary:
            primary_entries.append(occ)

    if len(primary_entries) > 1:
        raise BadRequestError(
            "Only one primary guest may be designated per booking.",
            code="multiple_primary_guests",
        )
    if (
        len(primary_entries) == 1
        and primary_entries[0].guest_id is not None
        and primary_entries[0].guest_id != primary_guest_id
    ):
        raise BadRequestError(
            "Primary occupant guest_id must match booking primary_guest_id.",
            code="primary_guest_mismatch",
        )
