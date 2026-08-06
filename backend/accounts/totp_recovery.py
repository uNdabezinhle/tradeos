"""TOTP recovery codes — hashed at rest, single-use."""

from __future__ import annotations

import hashlib
import secrets


def generate_recovery_codes(n: int = 8) -> list[str]:
    return [secrets.token_hex(4).upper() for _ in range(n)]


def hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def hash_codes(codes: list[str]) -> list[str]:
    return [hash_code(c) for c in codes]


def verify_and_consume(user, code: str) -> bool:
    """Return True if code matches a stored hash; remove it (single use)."""
    h = hash_code(code)
    hashes = list(user.totp_recovery_hashes or [])
    if h not in hashes:
        return False
    hashes.remove(h)
    user.totp_recovery_hashes = hashes
    user.save(update_fields=["totp_recovery_hashes"])
    return True
