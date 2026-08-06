"""Auth API smoke tests."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from wallet.models import Account
from wallet.services import account_balance

User = get_user_model()


@pytest.fixture
def api():
    return APIClient()


@pytest.mark.django_db
def test_register_creates_cash_account(api):
    resp = api.post(
        "/api/v1/auth/register/",
        {
            "email": "new@example.co.za",
            "password": "SecurePass1234!",
            "full_name": "Test Trader",
            "country": "ZA",
        },
        format="json",
    )
    assert resp.status_code == 201
    user = User.objects.get(email="new@example.co.za")
    cash = Account.objects.get(owner=user, type=Account.Type.USER_CASH)
    assert account_balance(cash) == 0


@pytest.mark.django_db
def test_login_and_me(api):
    User.objects.create_user(email="login@example.co.za", password="SecurePass1234!")
    resp = api.post(
        "/api/v1/auth/login/",
        {"email": "login@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    assert resp.status_code == 200
    assert "access" in resp.data
    assert "refresh" in resp.data
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    me = api.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert me.data["email"] == "login@example.co.za"


@pytest.mark.django_db
def test_failed_login_generic(api):
    resp = api.post(
        "/api/v1/auth/login/",
        {"email": "nobody@example.co.za", "password": "wrong-password-xx"},
        format="json",
    )
    assert resp.status_code == 400
