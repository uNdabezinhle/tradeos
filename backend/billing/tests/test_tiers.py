"""Tier enforcement and subscription dry-run."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from billing.enforcement import TierLimitError, assert_can_create_bot, pause_excess_bots_for_tier
from billing.models import Subscription, get_or_create_subscription
from bots.models import Bot

User = get_user_model()


@pytest.mark.django_db
def test_shadow_tier_limits_bots():
    user = User.objects.create_user(email="tier@example.co.za", password="SecurePass1234!")
    get_or_create_subscription(user)
    for i in range(2):
        Bot.objects.create(
            owner=user,
            name=f"b{i}",
            strategy_key="sma_crossover",
            strategy_params={"fast_period": 5, "slow_period": 20},
            execution_mode=Bot.ExecutionMode.SHADOW,
            status=Bot.Status.DRAFT,
        )
    with pytest.raises(TierLimitError):
        assert_can_create_bot(user, execution_mode="shadow", venue="paper")


@pytest.mark.django_db
def test_live_not_on_shadow_tier():
    user = User.objects.create_user(email="tier2@example.co.za", password="SecurePass1234!")
    get_or_create_subscription(user)
    with pytest.raises(TierLimitError, match="live"):
        assert_can_create_bot(user, execution_mode="live", venue="binance")


@pytest.mark.django_db
def test_downgrade_pauses_excess(settings):
    user = User.objects.create_user(email="tier3@example.co.za", password="SecurePass1234!")
    sub = get_or_create_subscription(user)
    sub.tier = "pro"
    sub.save()
    for i in range(3):
        Bot.objects.create(
            owner=user,
            name=f"run{i}",
            strategy_key="sma_crossover",
            strategy_params={"fast_period": 5, "slow_period": 20},
            execution_mode=Bot.ExecutionMode.SHADOW,
            status=Bot.Status.RUNNING,
        )
    paused = pause_excess_bots_for_tier(user, "shadow")
    assert paused >= 1
    assert Bot.objects.filter(owner=user, status=Bot.Status.PAUSED).count() >= 1


@pytest.mark.django_db
def test_checkout_disabled_and_dry_run(settings):
    settings.DEBUG = True
    settings.BILLING_ENABLED = False
    user = User.objects.create_user(email="bill@example.co.za", password="SecurePass1234!")
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"email": "bill@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")

    # Without mock/dry_run, force non-debug-mock path by claiming live billing off
    # and clearing debug mock: send provider stripe (no sandbox path)
    blocked = client.post(
        "/api/v1/billing/subscription/checkout/",
        {"tier": "trader", "provider": "stripe"},
        format="json",
    )
    assert blocked.status_code == 503

    dry = client.post(
        "/api/v1/billing/subscription/checkout/",
        {"tier": "trader", "provider": "paystack", "dry_run_activate": True},
        format="json",
    )
    assert dry.status_code == 200, dry.data
    assert dry.data["tier"] == "trader"
    sub = Subscription.objects.get(user=user)
    assert sub.tier == "trader"


@pytest.mark.django_db
def test_tiers_public():
    client = APIClient()
    resp = client.get("/api/v1/billing/tiers/")
    assert resp.status_code == 200
    keys = {t["key"] for t in resp.data}
    assert keys == {"shadow", "trader", "pro", "desk"}
    assert all(t["performance_fees"] is False for t in resp.data)
