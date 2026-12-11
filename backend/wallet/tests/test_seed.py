"""Seed cash command and DEBUG-only API."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from wallet.services import account_balance, ensure_cash_account

User = get_user_model()


@pytest.mark.django_db
def test_seed_cash_command():
    user = User.objects.create_user(email="seed@example.co.za", password="SecurePass1234!")
    call_command("seed_cash", "seed@example.co.za", amount="5000")
    bal = account_balance(ensure_cash_account(user))
    assert bal == Decimal("5000")


@pytest.mark.django_db
def test_seed_api_debug_only(settings):
    settings.DEBUG = True
    User.objects.create_user(email="seed2@example.co.za", password="SecurePass1234!")
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"email": "seed2@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    resp = client.post("/api/v1/wallet/seed/", {"amount": "2500"}, format="json")
    assert resp.status_code == 200, resp.data
    assert Decimal(resp.data["balance"]) == Decimal("2500")
    assert "does not hold client funds" in resp.data["disclaimer"].lower()


# ---------------------------------------------------------------- demo cash on servers
def _client(email):
    User.objects.create_user(email=email, password="SecurePass1234!")
    client = APIClient()
    login = client.post("/api/v1/auth/login/",
                        {"email": email, "password": "SecurePass1234!"}, format="json")
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    return client


@pytest.mark.django_db
def test_seed_off_on_server_without_flag(settings):
    settings.DEBUG = False
    settings.DEMO_CASH_ENABLED = False
    client = _client("s3@example.co.za")
    assert client.get("/api/v1/wallet/seed/").data["enabled"] is False
    assert client.post("/api/v1/wallet/seed/", {"amount": "100"}, format="json").status_code == 403


@pytest.mark.django_db
def test_seed_on_server_with_flag_and_caps(settings):
    settings.DEBUG = False
    settings.DEMO_CASH_ENABLED = True
    settings.DEMO_CASH_MAX_SEED = "10000"
    settings.DEMO_CASH_MAX_BALANCE = "15000"
    client = _client("s4@example.co.za")
    st = client.get("/api/v1/wallet/seed/").data
    assert st["enabled"] is True and st["max_seed"] == "10000"
    assert client.post("/api/v1/wallet/seed/", {"amount": "20000"},
                       format="json").status_code == 400
    assert client.post("/api/v1/wallet/seed/", {"amount": "10000"},
                       format="json").status_code == 200
    over = client.post("/api/v1/wallet/seed/", {"amount": "6000"}, format="json")
    assert over.status_code == 400 and "at most" in over.data["detail"]
    ok = client.post("/api/v1/wallet/seed/", {"amount": "5000"}, format="json")
    assert ok.status_code == 200 and Decimal(ok.data["balance"]) == Decimal("15000")


@pytest.mark.django_db
@pytest.mark.parametrize("flag", ["POOLS_LIVE_ENABLED", "LIVE_TRADING_ENABLED"])
def test_seed_blocked_when_real_money_on(settings, flag):
    settings.DEBUG = False
    settings.DEMO_CASH_ENABLED = True
    setattr(settings, flag, True)
    client = _client(f"s5-{flag.lower()}@example.co.za")
    resp = client.post("/api/v1/wallet/seed/", {"amount": "100"}, format="json")
    assert resp.status_code == 403 and "off while" in resp.data["detail"]


@pytest.mark.django_db
def test_seed_blocked_when_live_funding(settings, monkeypatch):
    from wallet import demo_cash, funding

    settings.DEMO_CASH_ENABLED = True
    monkeypatch.setattr(funding, "mode", lambda: "live")
    assert "wallet funding" in demo_cash.blocked_reason()


@pytest.mark.django_db
def test_health_reports_demo_cash(settings):
    settings.DEBUG = False
    settings.DEMO_CASH_ENABLED = True
    assert APIClient().get("/api/v1/ops/health/").data["demo_cash_enabled"] is True
