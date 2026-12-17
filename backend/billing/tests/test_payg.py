"""Pay-as-you-go: payments mode, purchases, credits, add-ons, renewals, referrals."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from billing import payments as pay
from billing.models import (
    AddOn,
    ComputeUsage,
    CreditEntry,
    Invoice,
    Purchase,
    Subscription,
    effective_tier_key,
    get_or_create_subscription,
)

User = get_user_model()
D = Decimal


@pytest.fixture
def sandbox(settings):
    settings.PAYSTACK_SANDBOX = True  # no secret + TESTING -> Paystack mocks
    settings.PAYSTACK_SECRET_KEY = ""
    return settings


def make_user(email="pay@example.co.za", tier="shadow"):
    u = User.objects.create_user(email=email, password="SecurePass1234!")
    sub = get_or_create_subscription(u)
    sub.tier = tier
    sub.save()
    return u


def client_for(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def paid(p: Purchase, amount=None):
    return pay.confirm_purchase(p.reference, {
        "status": "success", "currency": "ZAR",
        "amount": int((amount if amount is not None else p.amount_zar) * 100)})


# ------------------------------------------------------------------ mode
def test_mode(settings):
    settings.PAYSTACK_SANDBOX = False
    settings.PAYSTACK_SECRET_KEY = ""
    settings.BILLING_ENABLED = False
    assert pay.mode() == "off" and not pay.paywalls_on()
    settings.PAYSTACK_SECRET_KEY = "sk_test_x"
    assert pay.mode() == "sandbox"
    settings.PAYSTACK_SECRET_KEY = "sk_live_x"
    assert pay.mode() == "off"  # live key without BILLING_ENABLED does nothing
    settings.BILLING_ENABLED = True
    assert pay.mode() == "live"


@pytest.mark.django_db
def test_paywalls_off_when_payments_off(settings):
    settings.PAYSTACK_SANDBOX = False
    settings.PAYSTACK_SECRET_KEY = ""
    u = make_user()
    for _ in range(50):  # far past the free allowance
        pay.charge_compute(u, "optimize")
    assert ComputeUsage.objects.count() == 0
    pay.assert_interval_allowed(u, "1m")  # no paywall


# ------------------------------------------------------------------ purchases
@pytest.mark.django_db
def test_buy_credits_flow(sandbox):
    u = make_user()
    c = client_for(u)
    r = c.post("/api/v1/billing/purchases/", {"kind": "credits", "pack": "credits_500"},
               format="json")
    assert r.status_code == 201, r.data
    assert r.data["authorization_url"].startswith("https://") and r.data["amount_zar"] == "199.00"
    p = Purchase.objects.get(reference=r.data["reference"])
    paid(p)
    paid(p)  # webhook retried: no double credit
    assert pay.credit_balance(u) == 500
    assert c.get("/api/v1/billing/catalog/").data["usage"]["credits"] == 500


@pytest.mark.django_db
def test_wrong_amount_is_not_fulfilled(sandbox):
    u = make_user()
    p, _ = pay.start_purchase(u, Purchase.Kind.CREDITS, item={"credits": 100},
                              amount_zar=D("49"), description="100 credits")
    paid(p, amount=D("1"))
    p.refresh_from_db()
    assert p.status == Purchase.Status.FAILED and pay.credit_balance(u) == 0


@pytest.mark.django_db
def test_webhook_routes_purchase(sandbox, client):
    u = make_user()
    p, _ = pay.start_purchase(u, Purchase.Kind.CREDITS, item={"credits": 100},
                              amount_zar=D("49"), description="100 credits")
    settings_dbg = sandbox
    settings_dbg.DEBUG = True  # unsigned webhook accepted only in DEBUG
    r = client.post("/api/v1/billing/webhooks/paystack/", {
        "event": "charge.success",
        "data": {"reference": p.reference, "status": "success", "amount": 4900,
                 "currency": "ZAR", "metadata": {"purpose": "purchase:credits"}}},
        content_type="application/json")
    assert r.status_code == 200
    assert pay.credit_balance(u) == 100


@pytest.mark.django_db
def test_purchases_refused_when_payments_off(settings):
    settings.PAYSTACK_SANDBOX = False
    settings.PAYSTACK_SECRET_KEY = ""
    r = client_for(make_user()).post("/api/v1/billing/purchases/",
                                     {"kind": "credits", "pack": "credits_100"}, format="json")
    assert r.status_code == 503 and r.data["code"] == "payments_off"


# ------------------------------------------------------------------ credits
@pytest.mark.django_db
def test_allowance_then_credits_then_402(sandbox):
    u = make_user()  # shadow: 30 free units a month
    for _ in range(3):
        pay.charge_compute(u, "optimize")  # 30 units
    assert pay.allowance_status(u)["remaining"] == 0
    with pytest.raises(pay.PaymentRequired):
        pay.charge_compute(u, "backtest")
    CreditEntry.objects.create(user=u, delta=12, reason="purchase")
    pay.charge_compute(u, "optimize")  # 10 from credits
    assert pay.credit_balance(u) == 2
    with pytest.raises(pay.PaymentRequired):
        pay.charge_compute(u, "grid")  # needs 5, has 2


@pytest.mark.django_db
def test_backtest_endpoint_402_and_refund_on_bad_input(sandbox):
    u = make_user()
    c = client_for(u)
    # A rejected request (no strategy) is refunded
    r = c.post("/api/v1/backtest/", {}, format="json")
    assert r.status_code == 400
    assert ComputeUsage.objects.filter(user=u).count() == 0
    for _ in range(3):
        pay.charge_compute(u, "optimize")
    r = c.post("/api/v1/backtest/", {"strategy_key": "sma_crossover"}, format="json")
    assert r.status_code == 402 and r.data["code"] == "credits_required"


@pytest.mark.django_db
def test_unlimited_plan_never_charges_credits(sandbox):
    u = make_user(tier="desk")
    CreditEntry.objects.create(user=u, delta=5, reason="purchase")
    for _ in range(300):
        pay.charge_compute(u, "optimize")
    assert pay.credit_balance(u) == 5


# ------------------------------------------------------------------ add-ons
@pytest.mark.django_db
def test_fast_bots_paywall_and_addon(sandbox):
    u = make_user(tier="trader")
    with pytest.raises(pay.PaymentRequired):
        pay.assert_interval_allowed(u, "1m")
    pay.assert_interval_allowed(u, "1h")
    p, _ = pay.start_purchase(u, Purchase.Kind.FAST_BOTS, item={"quantity": 1},
                              amount_zar=D("99"), description="Fast bots")
    paid(p)
    pay.assert_interval_allowed(u, "5m")
    pro = make_user("pro@example.co.za", tier="pro")
    pay.assert_interval_allowed(pro, "1m")  # included
    r = client_for(pro).post("/api/v1/billing/purchases/", {"kind": "fast_bots"},
                             format="json")
    assert r.data["code"] == "included"


@pytest.mark.django_db
def test_extra_bot_slots_raise_limit(sandbox):
    from billing.enforcement import TierLimitError, assert_can_create_bot
    from bots.models import Bot

    u = make_user()  # shadow: 2 bots
    for i in range(2):
        Bot.objects.create(owner=u, name=f"b{i}", venue="paper", symbol="BTC/USDT",
                           strategy_key="sma_crossover", status=Bot.Status.RUNNING)
    with pytest.raises(TierLimitError):
        assert_can_create_bot(u, execution_mode="shadow", venue="paper")
    p, _ = pay.start_purchase(u, Purchase.Kind.EXTRA_BOTS, item={"quantity": 2},
                              amount_zar=D("98"), description="2 slots")
    paid(p)
    assert pay.extra_bot_slots(u) == 2
    assert_can_create_bot(u, execution_mode="shadow", venue="paper")
    AddOn.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert pay.extra_bot_slots(u) == 0


# ------------------------------------------------------------------ subscriptions
@pytest.mark.django_db
def test_activation_idempotent_and_saves_card():
    from billing.services import activate_paid_subscription

    u = make_user()
    auth = {"authorization_code": "AUTH_x", "reusable": True, "last4": "4081", "brand": "visa"}
    for _ in range(2):  # webhook delivered twice
        activate_paid_subscription(user_id=u.id, tier="trader", provider="paystack",
                                   reference="ref-1", amount=29900, authorization=auth)
    sub = Subscription.objects.get(user=u)
    days = (sub.current_period_end - timezone.now()).days
    assert 28 <= days <= 30 and Invoice.objects.filter(user=u).count() == 1
    assert sub.paystack_authorization_code == "AUTH_x" and sub.card_last4 == "4081"
    # A renewal of the same plan extends from the current end
    activate_paid_subscription(user_id=u.id, tier="trader", provider="paystack",
                               reference="ref-2", amount=29900)
    sub.refresh_from_db()
    assert (sub.current_period_end - timezone.now()).days >= 58


@pytest.mark.django_db
def test_paid_plan_expires_after_grace():
    u = make_user(tier="trader")
    sub = Subscription.objects.get(user=u)
    sub.provider = "paystack"
    sub.current_period_end = timezone.now() - timedelta(days=1)
    sub.save()
    def fresh():
        return User.objects.get(pk=u.pk)  # no cached subscription

    assert effective_tier_key(fresh()) == "trader"  # inside the 3-day grace
    sub.current_period_end = timezone.now() - timedelta(days=4)
    sub.save()
    assert effective_tier_key(fresh()) == "shadow"
    sub.provider = "manual"  # demo/manual plans don't expire
    sub.save()
    assert effective_tier_key(fresh()) == "trader"


@pytest.mark.django_db
def test_renewal_charges_saved_card_and_lapses_unpaid(sandbox):
    from bots.models import Bot

    good = make_user("good@example.co.za", tier="trader")
    s = Subscription.objects.get(user=good)
    s.provider, s.paystack_authorization_code = "paystack", "AUTH_ok"
    s.current_period_end = timezone.now() + timedelta(hours=6)
    s.save()
    gone = make_user("gone@example.co.za", tier="trader")
    s2 = Subscription.objects.get(user=gone)
    s2.provider = "paystack"
    s2.current_period_end = timezone.now() - timedelta(days=5)
    s2.save()
    for i in range(4):
        Bot.objects.create(owner=gone, name=f"g{i}", venue="paper", symbol="BTC/USDT",
                           strategy_key="sma_crossover", status=Bot.Status.RUNNING)
    out = pay.renew_due_subscriptions()
    assert out == {"renewed": 1, "failed": 0, "lapsed": 1}
    s.refresh_from_db()
    assert (s.current_period_end - timezone.now()).days >= 29
    s2.refresh_from_db()
    assert s2.status == Subscription.Status.CANCELLED
    assert Bot.objects.filter(owner=gone, status=Bot.Status.RUNNING).count() == 2


@pytest.mark.django_db
def test_webhook_ignores_underpaid_subscription(client, settings):
    settings.DEBUG = True
    u = make_user()
    r = client.post("/api/v1/billing/webhooks/paystack/", {
        "event": "charge.success",
        "data": {"reference": "tos_x", "status": "success", "amount": 100, "currency": "ZAR",
                 "metadata": {"user_id": str(u.id), "tier": "pro", "interval": "monthly"}}},
        content_type="application/json")
    assert r.data.get("ignored") == "amount_mismatch"
    assert effective_tier_key(u) == "shadow"


# ------------------------------------------------------------------ referrals
@pytest.mark.django_db
def test_referrals_only_configured_https(settings):
    from billing.models import ReferralClick

    settings.BINANCE_REFERRAL_URL = "https://accounts.binance.com/register?ref=ABC"
    settings.LUNO_REFERRAL_URL = "http://insecure.example"
    settings.ALPACA_REFERRAL_URL = ""
    c = client_for(make_user())
    d = c.get("/api/v1/billing/referrals/").data
    assert [x["venue"] for x in d["links"]] == ["binance"] and "commission" in d["disclosure"]
    assert c.post("/api/v1/billing/referrals/binance/click/").status_code == 204
    assert c.post("/api/v1/billing/referrals/luno/click/").status_code == 404
    assert ReferralClick.objects.count() == 1
