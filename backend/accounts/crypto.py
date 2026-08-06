"""Fernet helpers for venue API credentials. Key never stored in the database."""

from __future__ import annotations

import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class CredentialCryptoError(Exception):
    pass


def _fernet() -> Fernet:
    key = getattr(settings, "CREDENTIAL_KEY", "") or ""
    if not key:
        # Dev/test fallback. Production must set CREDENTIAL_KEY from a secrets manager.
        if settings.DEBUG or getattr(settings, "TESTING", False):
            key = Fernet.generate_key().decode()
            # Persist for the process so encrypt/decrypt match within one run.
            settings.CREDENTIAL_KEY = key
        else:
            raise CredentialCryptoError("CREDENTIAL_KEY is not configured")
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_credentials(api_key: str, api_secret: str) -> bytes:
    payload = json.dumps({"api_key": api_key, "api_secret": api_secret}).encode()
    return _fernet().encrypt(payload)


def decrypt_credentials(ciphertext: bytes) -> dict[str, str]:
    try:
        raw = _fernet().decrypt(bytes(ciphertext))
    except InvalidToken as exc:
        raise CredentialCryptoError("Credential decryption failed") from exc
    data = json.loads(raw.decode())
    return {"api_key": data["api_key"], "api_secret": data["api_secret"]}


def key_hint(api_key: str) -> str:
    if not api_key:
        return ""
    return api_key[-4:] if len(api_key) >= 4 else api_key
