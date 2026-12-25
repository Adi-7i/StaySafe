"""Security helpers: password hashing, opaque token hashing, and masking.

Auth method (server-side opaque bearer tokens backed by PostgreSQL) is
provisional pending business confirmation of authentication and session lifecycle.
"""

import base64
import hashlib
import hmac
import secrets

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 64
_SCHEME = "scrypt"


def hash_password(password: str) -> str:
    """Hash a plaintext password using memory-hard stdlib scrypt with random salt."""
    if not password:
        raise ValueError("Password must not be empty.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"{_SCHEME}${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${digest_b64}"


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    if not password or not encoded_hash:
        return False
    parts = encoded_hash.split("$")
    if len(parts) != 6 or parts[0] != _SCHEME:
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


def generate_opaque_token() -> str:
    """Generate a high-entropy URL-safe bearer token for staff sessions."""
    return secrets.token_urlsafe(32)


def hash_opaque_token(token: str) -> str:
    """Return SHA-256 hex digest so raw session tokens are never stored."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
