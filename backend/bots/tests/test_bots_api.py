"""Bot lifecycle API tests."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from wallet.services import seed_cash

User = get_user_model()


@pytest.fixture
def auth_client(db):
    user = User.objects.create_user(
        email="botter@example.co.za", password="SecurePass1234!"
    )
    seed_cash(user, Decimal("10000"), reference="seed-bot-tests")
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"email": "botter@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    client.user = user
    return client


@pytest.mark.django_db
def test_create_bot_defaults_to_shadow(auth_client):
    resp = auth_client.post(
        "/api/v1/bots/",
        {
            "name": "BTC trend",
            "venue": "paper",
            "symbol": "BTC/USDT",
            "interval": "1h",
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "allocation": "0",
            "max_position_pct": "25.00",
            "stop_loss_pct": "5.00",
            "execution_mode": "shadow",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.data
    assert resp.data["execution_mode"] == "shadow"
    assert resp.data["status"] == "draft"


@pytest.mark.django_db
def test_new_bots_cannot_start_live(auth_client, settings):
    """Demo-first: live is reached via /promote/, never at creation."""
    settings.LIVE_TRADING_ENABLED = True
    resp = auth_client.post(
        "/api/v1/bots/",
        {
            "name": "Live bot",
            "venue": "binance",
            "symbol": "BTC/USDT",
            "interval": "1h",
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "allocation": "0",
            "execution_mode": "live",
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "demo wallet" in str(resp.data["execution_mode"])


@pytest.mark.django_db
def test_start_with_zero_allocation_rejected(auth_client):
    create = auth_client.post(
        "/api/v1/bots/",
        {
            "name": "No capital",
            "venue": "paper",
            "symbol": "BTC/USDT",
            "interval": "1h",
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "allocation": "0",
            "execution_mode": "shadow",
        },
        format="json",
    )
    bot_id = create.data["id"]
    start = auth_client.post(f"/api/v1/bots/{bot_id}/start/")
    assert start.status_code == 400


@pytest.mark.django_db
def test_strategies_list(auth_client):
    resp = auth_client.get("/api/v1/strategies/")
    assert resp.status_code == 200
    keys = {s["key"] for s in resp.data}
    assert "sma_crossover" in keys
    assert "rsi_mean_reversion" in keys
