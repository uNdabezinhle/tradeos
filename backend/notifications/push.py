"""Firebase Cloud Messaging (HTTP v1) sender.

Configure with FCM_SERVICE_ACCOUNT_JSON (the service-account JSON itself, or a
path to it). Access tokens are minted locally from the service account (JWT
bearer grant) and cached until shortly before they expire.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import httpx
import jwt
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger("notifications")
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TOKEN_CACHE = "fcm:access_token"


def service_account() -> dict[str, Any] | None:
    raw = getattr(settings, "FCM_SERVICE_ACCOUNT_JSON", "") or ""
    if not raw:
        return None
    try:
        if raw.strip().startswith("{"):
            return json.loads(raw)
        if os.path.exists(raw):
            with open(raw, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        logger.warning("FCM service account could not be read")
    return None


def configured() -> bool:
    sa = service_account()
    return bool(sa and sa.get("project_id") and sa.get("private_key") and sa.get("client_email"))


def _access_token(sa: dict[str, Any]) -> str:
    cached = cache.get(TOKEN_CACHE)
    if cached:
        return cached
    now = int(time.time())
    assertion = jwt.encode(
        {"iss": sa["client_email"], "scope": SCOPE, "aud": sa.get("token_uri",
         "https://oauth2.googleapis.com/token"), "iat": now, "exp": now + 3600},
        sa["private_key"], algorithm="RS256",
    )
    resp = httpx.post(sa.get("token_uri", "https://oauth2.googleapis.com/token"), data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion,
    }, timeout=10.0)
    resp.raise_for_status()
    data = resp.json()
    token = data["access_token"]
    cache.set(TOKEN_CACHE, token, max(60, int(data.get("expires_in", 3600)) - 120))
    return token


def send(device_token: str, title: str, body: str, data: dict[str, Any] | None = None) -> str:
    """Returns "sent", "invalid" (token should be dropped) or "failed: …"."""
    sa = service_account()
    if not sa:
        return "skipped: FCM not configured"
    try:
        token = _access_token(sa)
        resp = httpx.post(
            f"https://fcm.googleapis.com/v1/projects/{sa['project_id']}/messages:send",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": {
                "token": device_token,
                "notification": {"title": title[:100], "body": body[:240]},
                "data": {k: str(v) for k, v in (data or {}).items()},
                "android": {"priority": "high"},
                "apns": {"payload": {"aps": {"sound": "default"}}},
            }}, timeout=10.0)
    except Exception as exc:
        logger.warning("FCM send failed: %s", exc)
        return f"failed: {str(exc)[:80]}"
    if resp.status_code == 200:
        return "sent"
    if resp.status_code in (400, 404) and ("UNREGISTERED" in resp.text
                                           or "INVALID_ARGUMENT" in resp.text):
        return "invalid"
    return f"failed: HTTP {resp.status_code}"
