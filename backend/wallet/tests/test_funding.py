"""Wallet funding: Paystack top-ups, bank accounts, withdrawals, webhooks."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db.models import Sum
from rest_framework.test import APIClient

from billing import providers
from wallet import funding, fx
from wallet.models import Deposit, LedgerEntry, Withdrawal
from wallet.services import account_balance, ensure_cash_account, seed_cash

D = Decimal
User = get_user_model()


@pytest.fixture(autouse=True)
def fixed_rate(monkeypatch, settings):
    settings.PAYSTACK_SECRET_KEY = ""
    settings.WALLET_FX_SPREAD_PCT = "1"
    monkeypatch.setattr(fx, "mid_rate", lambda: D("18.00"))


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="alice@example.co.za", password="SecurePass1234!")


@pytest.fixture
def staff(db):
    return User.objects.create_user(email="ops@example.co.za", password="SecurePass1234!",
                                    is_staff=True)


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def cash(u):
    return account_balance(ensure_cash_account(u))


def ledger_balanced():
    return (LedgerEntry.objects.aggregate(s=Sum("amount"))["s"] or 0) == 0


def paid(dep, **over):
    return {"status": "success", "amount": int(dep.amount_zar * 100), "currency": "ZAR", **over}


# ------------------------------------------------------------------ mode
def test_mode(settings):
    assert funding.mode() == "sandbox"  # tests, no key
    settings.PAYSTACK_SECRET_KEY = "sk_live_x"
    assert funding.mode() == "off"
    settings.WALLET_FUNDING_ENABLED = settings.BILLING_ENABLED = True
    settings.LEGAL_LIVE_APPROVED = True
    assert funding.mode() == "live"
    settings.PAYSTACK_SECRET_KEY = "sk_test_x"
    assert funding.mode() == "sandbox"


def test_off_blocks_everything(alice, settings):
    settings.PAYSTACK_SECRET_KEY = "sk_live_x"
    r = api(alice).post("/api/v1/wallet/deposits/", {"amount_zar": "500"}, format="json")
    assert r.status_code == 403 and r.data["code"] == "funding_off"
    assert api(alice).get("/api/v1/wallet/funding/").data["mode"] == "off"


# ------------------------------------------------------------------ deposits
def test_deposit_flow_credits_usdt_at_quoted_rate(alice, monkeypatch):
    r = api(alice).post("/api/v1/wallet/deposits/", {"amount_zar": "1818"}, format="json")
    assert r.status_code == 201 and r.data["authorization_url"].startswith("https://")
    dep = Deposit.objects.get()
    assert dep.rate_zar_per_usdt == D("18.18") and dep.amount_usdt == D("100")
    monkeypatch.setattr(providers, "paystack_verify",
                        lambda ref, **k: {"status": True, "data": paid(dep)})
    r = api(alice).post(f"/api/v1/wallet/deposits/{dep.reference}/verify/")
    assert r.status_code == 200 and r.data["status"] == "credited"
    assert cash(alice) == D("100")
    # Verifying again (or the webhook arriving later) never double-credits.
    api(alice).post(f"/api/v1/wallet/deposits/{dep.reference}/verify/")
    funding.confirm_deposit(dep.reference, paid(dep))
    assert cash(alice) == D("100") and ledger_balanced()


@pytest.mark.parametrize("amount", ["50", "60000", "abc", "-5"])
def test_deposit_limits(alice, amount):
    r = api(alice).post("/api/v1/wallet/deposits/", {"amount_zar": amount}, format="json")
    assert r.status_code == 400


def test_amount_mismatch_is_flagged_not_credited(alice):
    dep, _ = funding.start_deposit(alice, "500")
    funding.confirm_deposit(dep.reference, paid(dep, amount=100))
    dep.refresh_from_db()
    assert dep.status == Deposit.Status.FAILED and "doesn't match" in dep.failure
    assert cash(alice) == 0


def test_cannot_verify_someone_elses_deposit(alice, staff):
    dep, _ = funding.start_deposit(alice, "500")
    r = api(staff).post(f"/api/v1/wallet/deposits/{dep.reference}/verify/")
    assert r.status_code == 404


def test_webhook_credits_deposit_and_skips_subscription(alice, settings):
    settings.DEBUG = True
    dep, _ = funding.start_deposit(alice, "909")
    body = {"event": "charge.success",
            "data": {**paid(dep), "reference": dep.reference,
                     "metadata": {"purpose": "wallet_deposit"}}}
    r = APIClient().post("/api/v1/billing/webhooks/paystack/", json.dumps(body),
                         content_type="application/json")
    assert r.status_code == 200
    assert cash(alice) == D("50")
    from billing.models import Subscription
    assert not Subscription.objects.filter(user=alice, provider="paystack").exists()


def test_stale_deposits_expire(alice):
    from datetime import timedelta

    from django.utils import timezone
    dep, _ = funding.start_deposit(alice, "500")
    Deposit.objects.filter(pk=dep.pk).update(created_at=timezone.now() - timedelta(hours=30))
    assert funding.expire_stale_deposits() == 1


# ------------------------------------------------------------------ bank accounts
def test_payout_method_keeps_only_last4(alice):
    r = api(alice).post("/api/v1/wallet/payout-methods/",
                        {"account_name": "Alice N", "account_number": "1234 5678 90",
                         "bank_code": "470010"}, format="json")
    assert r.status_code == 201 and r.data["account_last4"] == "7890"
    assert "account_number" not in r.data and "recipient_code" not in r.data
    over = api(alice).get("/api/v1/wallet/funding/").data
    assert len(over["payout_methods"]) == 1
    r = api(alice).delete(f"/api/v1/wallet/payout-methods/{r.data['id']}/")
    assert r.status_code == 204
    assert api(alice).get("/api/v1/wallet/funding/").data["payout_methods"] == []


def test_banks_list(alice):
    assert api(alice).get("/api/v1/wallet/banks/").data["banks"][0]["code"]


# ------------------------------------------------------------------ withdrawals
@pytest.fixture
def funded(alice):
    seed_cash(alice, D("500"), reference="seed-alice")
    pm = funding.add_payout_method(alice, account_name="Alice", account_number="1234567890",
                                   bank_code="470010")
    return alice, pm


def test_withdrawal_hold_approve_and_paid(funded, staff):
    alice, pm = funded
    r = api(alice).post("/api/v1/wallet/withdrawals/",
                        {"amount_usdt": "100", "payout_method_id": str(pm.id)}, format="json")
    assert r.status_code == 201
    w = Withdrawal.objects.get()
    assert w.rate_zar_per_usdt == D("17.82") and w.amount_zar == D("1782.00")
    assert cash(alice) == D("400")  # held straight away
    w = funding.approve_withdrawal(w, staff)
    assert w.status == Withdrawal.Status.PROCESSING and w.transfer_code
    funding.handle_transfer_event("transfer.success", {"reference": w.reference})
    w.refresh_from_db()
    assert w.status == Withdrawal.Status.PAID and cash(alice) == D("400")
    assert account_balance(funding.hold_account()) == 0 and ledger_balanced()


def test_failed_transfer_returns_funds(funded, staff):
    alice, pm = funded
    w = funding.request_withdrawal(alice, "50", pm.id)
    funding.approve_withdrawal(w, staff)
    funding.handle_transfer_event("transfer.failed", {"reference": w.reference})
    w.refresh_from_db()
    assert w.status == Withdrawal.Status.FAILED and cash(alice) == D("500")
    # A late duplicate event changes nothing.
    funding.handle_transfer_event("transfer.failed", {"reference": w.reference})
    assert cash(alice) == D("500") and ledger_balanced()


def test_cancel_and_reject_return_funds(funded, staff):
    alice, pm = funded
    w1 = funding.request_withdrawal(alice, "50", pm.id)
    r = api(alice).post(f"/api/v1/wallet/withdrawals/{w1.id}/cancel/")
    assert r.status_code == 200 and r.data["status"] == "cancelled"
    w2 = funding.request_withdrawal(alice, "60", pm.id)
    funding.reject_withdrawal(w2, staff, "Checks pending")
    assert cash(alice) == D("500")
    r = api(alice).post(f"/api/v1/wallet/withdrawals/{w2.id}/cancel/")
    assert r.status_code == 409


def test_withdrawal_guards(funded, staff, settings):
    alice, pm = funded
    post = lambda amt: api(alice).post(  # noqa: E731
        "/api/v1/wallet/withdrawals/", {"amount_usdt": amt, "payout_method_id": str(pm.id)},
        format="json")
    assert post("5").data["code"] == "too_small"
    assert post("600").data["code"] == "insufficient_cash"
    settings.WALLET_MAX_WITHDRAWAL_USDT_PER_DAY = "100"
    assert post("80").status_code == 201
    assert post("30").data["code"] == "daily_limit"
    other = User.objects.create_user(email="bob@example.co.za", password="SecurePass1234!")
    r = api(other).post("/api/v1/wallet/withdrawals/",
                        {"amount_usdt": "20", "payout_method_id": str(pm.id)}, format="json")
    assert r.data["code"] == "no_payout_method"
    w = Withdrawal.objects.get()
    with pytest.raises(funding.FundingError):
        funding.approve_withdrawal(w, alice)  # nobody approves their own payout


def test_provider_refusal_on_approve_returns_funds(funded, staff, monkeypatch):
    alice, pm = funded
    w = funding.request_withdrawal(alice, "100", pm.id)
    monkeypatch.setattr(providers, "paystack_transfer",
                        lambda **k: {"status": False, "message": "Insufficient balance"})
    w = funding.approve_withdrawal(w, staff)
    assert w.status == Withdrawal.Status.FAILED and cash(alice) == D("500")


def test_overview(funded):
    alice, _ = funded
    o = api(alice).get("/api/v1/wallet/funding/").data
    assert o["mode"] == "sandbox" and o["cash"].startswith("500")
    assert o["rates_zar_per_usdt"] == {"deposit": "18.180000", "withdrawal": "17.820000"}


def test_demo_cash_never_withdrawable_when_live(funded, monkeypatch):
    alice, pm = funded  # 500 USDT of seeded demo cash
    monkeypatch.setattr(funding, "mode", lambda: "live")
    with pytest.raises(funding.FundingError) as exc:
        funding.request_withdrawal(alice, "100", pm.id)
    assert exc.value.code == "demo_cash" and cash(alice) == D("500")
