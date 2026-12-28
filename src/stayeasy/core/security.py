"""Security helpers: Argon2id password hashing, rehashing, opaque tokens, masking.

Supports automatic Argon2id parameter rehashing and seamless verification of
legacy ``scrypt$`` hashes created during Phase 01 (always flagged for rehash).
"""

import base64
import hashlib
import hmac
import secrets
from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_LEGACY_SCRYPT_SCHEME = "scrypt"
_DEFAULT_TIME_COST = 3
_DEFAULT_MEMORY_COST_KIB = 65536
_DEFAULT_PARALLELISM = 4
_HASH_LEN = 32
_SALT_LEN = 16


@lru_cache(maxsize=8)
def _build_hasher(
    time_cost: int = _DEFAULT_TIME_COST,
    memory_cost_kib: int = _DEFAULT_MEMORY_COST_KIB,
    parallelism: int = _DEFAULT_PARALLELISM,
) -> PasswordHasher:
    return PasswordHasher(
        time_cost=time_cost,
        memory_cost=memory_cost_kib,
        parallelism=parallelism,
        hash_len=_HASH_LEN,
        salt_len=_SALT_LEN,
        type=Type.ID,
    )


@lru_cache(maxsize=1)
def _dummy_argon2_hash() -> str:
    # Random per-process secret solely for constant-time unknown-user verification.
    return _build_hasher().hash(secrets.token_urlsafe(32))


def validate_password_policy(
    password: str,
    *,
    email: str | None = None,
    min_length: int = 12,
    max_length: int = 256,
) -> None:
    """Validate passphrase-friendly password length and basic strength rules."""
    if not password or not password.strip():
        raise ValueError("Password must not be empty or whitespace only.")
    if len(password) < min_length:
        raise ValueError(f"Password must be at least {min_length} characters long.")
    if len(password) > max_length:
        raise ValueError(f"Password must not exceed {max_length} characters.")
    if len(set(password.strip())) < 4:
        raise ValueError("Password is too repetitive; choose a stronger passphrase.")
    if email:
        local_part = email.strip().lower().split("@", 1)[0]
        if len(local_part) >= 4 and local_part in password.lower():
            raise ValueError("Password must not contain your email username.")


def hash_password(
    password: str,
    *,
    time_cost: int = _DEFAULT_TIME_COST,
    memory_cost_kib: int = _DEFAULT_MEMORY_COST_KIB,
    parallelism: int = _DEFAULT_PARALLELISM,
) -> str:
    """Hash a plaintext password using Argon2id."""
    if not password:
        raise ValueError("Password must not be empty.")
    hasher = _build_hasher(time_cost, memory_cost_kib, parallelism)
    return hasher.hash(password)


def _verify_legacy_scrypt(password: str, encoded_hash: str) -> bool:
    parts = encoded_hash.split("$")
    if len(parts) != 6 or parts[0] != _LEGACY_SCRYPT_SCHEME:
        return False
    try:
        n_param, r_param, p_param = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.urlsafe_b64decode(parts[4].encode("ascii"))
        expected = base64.urlsafe_b64decode(parts[5].encode("ascii"))
    except (ValueError, TypeError):
        return False
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n_param,
        r=r_param,
        p=p_param,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def verify_and_check_rehash(
    password: str,
    encoded_hash: str,
    *,
    time_cost: int = _DEFAULT_TIME_COST,
    memory_cost_kib: int = _DEFAULT_MEMORY_COST_KIB,
    parallelism: int = _DEFAULT_PARALLELISM,
) -> tuple[bool, bool]:
    """Verify password and report whether stored hash needs Argon2id rehashing.

    Returns ``(is_valid, needs_rehash)``.
    """
    if not password or not encoded_hash:
        return False, False
    if encoded_hash.startswith(f"{_LEGACY_SCRYPT_SCHEME}$"):
        ok = _verify_legacy_scrypt(password, encoded_hash)
        return ok, ok  # Always upgrade legacy scrypt hashes to Argon2id on login.
    hasher = _build_hasher(time_cost, memory_cost_kib, parallelism)
    try:
        hasher.verify(encoded_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False
    return True, hasher.check_needs_rehash(encoded_hash)


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id (or legacy scrypt) hash."""
    valid, _ = verify_and_check_rehash(password, encoded_hash)
    return valid


def verify_dummy_password(password: str) -> None:
    """Run dummy Argon2id verification to reduce timing differences on unknown users."""
    verify_and_check_rehash(password[:256] or "dummy-timing-guard", _dummy_argon2_hash())


def generate_opaque_token() -> str:
    """Generate a high-entropy URL-safe bearer token (>= 256 bits) for staff sessions."""
    return secrets.token_urlsafe(32)


def hash_opaque_token(token: str) -> str:
    """Return SHA-256 hex digest so raw session tokens are never stored."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_identifier(value: str) -> str:
    """Return SHA-256 hex digest of a normalized login identifier (for throttling)."""
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()


def mask_identifier(value: str | None, *, visible_tail: int = 4) -> str | None:
    """Mask sensitive ID references (e.g., government IDs) for restricted views."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= visible_tail:
        return "*" * len(cleaned)
    return "*" * (len(cleaned) - visible_tail) + cleaned[-visible_tail:]
