"""API key create / verify for public API (Pro/Desk)."""

from __future__ import annotations

import hashlib
import secrets

from django.utils import timezone

from billing.enforcement import user_tier
from billing.models import ApiKey


class ApiKeyError(Exception):
    def __init__(self, message: str, code: str = "api_key"):
        super().__init__(message)
        self.code = code


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def create_api_key(user, name: str = "default") -> tuple[ApiKey, str]:
    tier = user_tier(user)
    if not tier.api_access:
        raise ApiKeyError(
            "API keys require Pro or Desk tier.",
            code="tier",
        )
    raw = f"tos_{secrets.token_urlsafe(32)}"
    prefix = raw[:12]
    row = ApiKey.objects.create(
        user=user,
        name=name[:64],
        prefix=prefix,
        key_hash=_hash(raw),
    )
    return row, raw  # raw shown once


def verify_api_key(raw: str):
    if not raw or not raw.startswith("tos_"):
        return None
    prefix = raw[:12]
    h = _hash(raw)
    try:
        key = ApiKey.objects.select_related("user").get(
            prefix=prefix, key_hash=h, revoked_at__isnull=True
        )
    except ApiKey.DoesNotExist:
        return None
    key.last_used_at = timezone.now()
    key.save(update_fields=["last_used_at"])
    return key.user


def revoke_api_key(user, key_id) -> None:
    updated = ApiKey.objects.filter(user=user, id=key_id, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )
    if not updated:
        raise ApiKeyError("Key not found.", code="not_found")
