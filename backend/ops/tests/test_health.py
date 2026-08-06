"""Ops health + kill switch."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.models import Bot

User = get_user_model()


@pytest.mark.django_db
def test_health_public():
    client = APIClient()
    resp = client.get("/api/v1/ops/health/")
    assert resp.status_code == 200
    assert "live_trading_enabled" in resp.data
    assert "legal_live_approved" in resp.data


@pytest.mark.django_db
def test_kill_switch_user_bots():
    user = User.objects.create_user(email="kill@example.co.za", password="SecurePass1234!")
    Bot.objects.create(
        owner=user,
        name="run",
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        status=Bot.Status.RUNNING,
    )
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"email": "kill@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    resp = client.post("/api/v1/ops/kill-switch/", {}, format="json")
    assert resp.status_code == 200
    assert resp.data["stopped"] == 1
    assert Bot.objects.get(owner=user).status == Bot.Status.STOPPED
