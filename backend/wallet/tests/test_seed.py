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
