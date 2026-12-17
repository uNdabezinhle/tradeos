"""Signed-in devices and login history for email/password accounts.

Every login creates an AuthSession and puts its id in the tokens as ``sid``.
Refreshing a token, and every API call, checks that the session hasn't been
revoked, so "Sign out this device" takes effect within one request.
Tokens issued before sessions existed carry no ``sid`` and keep working until
they expire (14 days at most).
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import AuthSession, LoginEvent

SID_CLAIM = "sid"
_SEEN_EVERY = timedelta(minutes=5)  # how often last_seen_at is written


def client_ip(request) -> str | None:
    if request is None:
        return None
    fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "")) or None
    if ip and not re.match(r"^[0-9a-fA-F:.]{2,45}$", ip):
        return None
    return ip


def device_label(user_agent: str) -> str:
    """'Chrome on Windows', 'Safari on iPhone', 'TRADΞOS app on Android'…"""
    ua = user_agent or ""
    if not ua:
        return "Unknown device"
    os_name = next((name for pat, name in (
        (r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android"),
        (r"Windows", "Windows"), (r"Mac OS X|Macintosh", "Mac"), (r"CrOS", "ChromeOS"),
        (r"Linux", "Linux"),
    ) if re.search(pat, ua)), "")
    app = next((name for pat, name in (
        (r"Dart/|dart:io", "TRADΞOS app"), (r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"),
        (r"Firefox/", "Firefox"), (r"SamsungBrowser/", "Samsung Internet"),
        (r"Chrome/|CriOS/", "Chrome"), (r"Safari/", "Safari"),
        (r"python-requests|curl|httpx", "Script"),
    ) if re.search(pat, ua)), "Browser")
    return f"{app} on {os_name}" if os_name else app


def _ua(request) -> str:
    return (request.META.get("HTTP_USER_AGENT", "") if request is not None else "")[:255]


def start_session(user, request) -> AuthSession:
    ua = _ua(request)
    return AuthSession.objects.create(
        user=user, user_agent=ua, device=device_label(ua), ip_address=client_ip(request),
    )


def tokens_for(user, request) -> dict:
    session = start_session(user, request)
    refresh = RefreshToken.for_user(user)
    refresh[SID_CLAIM] = str(session.id)
    return {"refresh": refresh, "access": refresh.access_token, "session": session}


def record_login(request, *, user=None, success: bool, reason: str = "") -> None:
    ua = _ua(request)
    LoginEvent.objects.create(
        user=user, success=success, reason=reason[:32],
        device=device_label(ua), ip_address=client_ip(request),
    )


def _cache_key(sid: str) -> str:
    return f"authsession:revoked:{sid}"


def is_revoked(sid: str | None) -> bool:
    """True if the session was revoked or no longer exists. Cached briefly."""
    if not sid:
        return False
    key = _cache_key(sid)
    hit = cache.get(key)
    if hit is not None:
        return hit
    try:
        uuid.UUID(str(sid))
    except ValueError:
        return True
    row = AuthSession.objects.filter(id=sid).values("revoked_at").first()
    revoked = row is None or row["revoked_at"] is not None
    cache.set(key, revoked, 30 if not revoked else 3600)
    return revoked


def touch(sid: str | None, request) -> None:
    """Update last_seen_at / IP, at most every few minutes per session."""
    if not sid:
        return
    key = f"authsession:seen:{sid}"
    if cache.get(key):
        return
    cache.set(key, 1, int(_SEEN_EVERY.total_seconds()))
    fields = {"last_seen_at": timezone.now()}
    ip = client_ip(request)
    if ip:
        fields["ip_address"] = ip
    AuthSession.objects.filter(id=sid, revoked_at__isnull=True).update(**fields)


def revoke(session: AuthSession) -> None:
    if session.revoked_at is None:
        session.revoked_at = timezone.now()
        session.save(update_fields=["revoked_at"])
    cache.set(_cache_key(str(session.id)), True, 3600)


def active_sessions(user):
    """Sessions that could still be used (not revoked, refresh token not expired)."""
    lifetime = settings.SIMPLE_JWT.get("REFRESH_TOKEN_LIFETIME", timedelta(days=14))
    return AuthSession.objects.filter(
        user=user, revoked_at__isnull=True, last_seen_at__gte=timezone.now() - lifetime,
    )
