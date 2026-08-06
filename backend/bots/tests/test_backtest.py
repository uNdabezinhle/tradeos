"""Backtest labelled SIMULATED; metrics present."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.backtest import DISCLAIMER, generate_synthetic_candles, run_backtest

User = get_user_model()


def test_backtest_engine_simulated_label():
    candles = generate_synthetic_candles(n=120, seed=7)
    result = run_backtest(
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        symbol="BTC/USDT",
        candles=candles,
        allocation=Decimal("10000"),
    )
    assert result.mode == "SIMULATED"
    assert result.disclaimer == DISCLAIMER
    assert "total_return_pct" in result.metrics
    assert "sharpe" in result.metrics
    assert "max_drawdown_pct" in result.metrics
    assert "win_rate_pct" in result.metrics
    assert "trades" in result.metrics
    assert len(result.equity_curve) == 120


@pytest.mark.django_db
def test_backtest_api(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.DEBUG = True
    User.objects.create_user(email="bt@example.co.za", password="SecurePass1234!")
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"email": "bt@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    resp = client.post(
        "/api/v1/backtest/",
        {
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "symbol": "BTC/USDT",
            "allocation": "10000",
            "use_synthetic": True,
            "bars": 100,
        },
        format="json",
    )
    assert resp.status_code == 200, resp.data
    assert resp.data["mode"] == "SIMULATED"
    assert "disclaimer" in resp.data
    assert "Not indicative" in resp.data["disclaimer"]
    assert "metrics" in resp.data
