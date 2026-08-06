"""Live trading gates — TOTP, platform flags, read-only credentials."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model

from accounts.crypto import encrypt_credentials, key_hint
from accounts.models import VenueCredential
from bots.live_gates import LiveGateError, assert_credential_for_live, assert_user_can_use_live

User = get_user_model()


@pytest.mark.django_db
def test_live_requires_platform_flags(settings):
    settings.LIVE_TRADING_ENABLED = False
    settings.LEGAL_LIVE_APPROVED = False
    user = User.objects.create_user(
        email="live@example.co.za",
        password="SecurePass1234!",
        totp_enabled=True,
        live_trading_enabled=True,
    )
    with pytest.raises(LiveGateError, match="platform"):
        assert_user_can_use_live(user)


@pytest.mark.django_db
def test_live_requires_totp(settings):
    settings.LIVE_TRADING_ENABLED = True
    settings.LEGAL_LIVE_APPROVED = True
    user = User.objects.create_user(
        email="live2@example.co.za",
        password="SecurePass1234!",
        totp_enabled=False,
    )
    with pytest.raises(LiveGateError, match="TOTP"):
        assert_user_can_use_live(user)


@pytest.mark.django_db
def test_read_only_credential_rejected(settings):
    settings.DEBUG = True
    settings.LIVE_TRADING_ENABLED = True
    settings.LEGAL_LIVE_APPROVED = True
    user = User.objects.create_user(
        email="live3@example.co.za",
        password="SecurePass1234!",
        totp_enabled=True,
        live_trading_enabled=True,
    )
    VenueCredential.objects.create(
        user=user,
        venue="binance",
        label="ro",
        ciphertext=encrypt_credentials("key1234", "secret"),
        key_hint=key_hint("key1234"),
        is_read_only=True,
    )
    with pytest.raises(LiveGateError) as ei:
        assert_credential_for_live(user, "binance")
    assert ei.value.code == "credential_read_only"


@pytest.mark.django_db
def test_create_live_bot_blocked_without_flags(settings):
    settings.LIVE_TRADING_ENABLED = False
    settings.LEGAL_LIVE_APPROVED = False
    from rest_framework.test import APIClient

    user = User.objects.create_user(
        email="live4@example.co.za",
        password="SecurePass1234!",
        totp_enabled=True,
        live_trading_enabled=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.post(
        "/api/v1/bots/",
        {
            "name": "Live attempt",
            "venue": "binance",
            "symbol": "BTC/USDT",
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "execution_mode": "live",
            "acknowledge_live_risk": True,
        },
        format="json",
    )
    assert resp.status_code == 400
