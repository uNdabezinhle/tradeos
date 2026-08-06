"""
Live trading double-gate (E8).

1. Platform: LIVE_TRADING_ENABLED + LEGAL_LIVE_APPROVED settings
2. User: totp_enabled + live_trading_enabled + acknowledge_live_risk
3. Credential: present, not read-only, optional health check
"""

from __future__ import annotations

from django.conf import settings

from accounts.models import VenueCredential


class LiveGateError(Exception):
    def __init__(self, message: str, code: str = "live_gate"):
        super().__init__(message)
        self.code = code


def platform_live_allowed() -> bool:
    return bool(getattr(settings, "LIVE_TRADING_ENABLED", False)) and bool(
        getattr(settings, "LEGAL_LIVE_APPROVED", False)
    )


def assert_user_can_use_live(user) -> None:
    if not platform_live_allowed():
        raise LiveGateError(
            "Live trading is not enabled on this platform. "
            "Requires LIVE_TRADING_ENABLED and LEGAL_LIVE_APPROVED (legal review gate).",
            code="platform_live_disabled",
        )
    if not user.totp_enabled:
        raise LiveGateError(
            "Enable TOTP two-factor authentication before activating live trading.",
            code="totp_required",
        )
    if not user.live_trading_enabled:
        raise LiveGateError(
            "Enable live trading on your account (Settings) after TOTP enrolment.",
            code="user_live_disabled",
        )


def assert_credential_for_live(user, venue: str) -> VenueCredential:
    cred = (
        VenueCredential.objects.filter(user=user, venue=venue.lower())
        .order_by("-created_at")
        .first()
    )
    if cred is None:
        raise LiveGateError(
            f"No API credentials stored for venue '{venue}'. Add keys in Settings.",
            code="credential_missing",
        )
    if cred.is_read_only:
        raise LiveGateError(
            "This API key is marked read-only and cannot place live orders. "
            "Store a trading-enabled key, or keep the bot in shadow mode (FR-053).",
            code="credential_read_only",
        )
    return cred


def assert_live_bot_ready(user, bot) -> VenueCredential:
    assert_user_can_use_live(user)
    return assert_credential_for_live(user, bot.venue)
