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


def test_sharpe_annualised_by_bar_size():
    from decimal import Decimal as _D

    from bots.backtest import generate_synthetic_candles, periods_per_year, run_backtest

    hourly = generate_synthetic_candles(400, step_seconds=3600)
    from dataclasses import replace
    daily = [replace(c, ts=i * 86400) for i, c in enumerate(hourly)]  # same prices, daily bars
    assert periods_per_year(hourly) == 8760 and periods_per_year(daily) == 365
    kw = {"strategy_key": "sma_crossover", "strategy_params": {"fast_period": 5,
          "slow_period": 20}, "symbol": "BTC/USDT", "allocation": _D("10000")}
    sh = _D(run_backtest(candles=hourly, **kw).metrics["sharpe"])
    sd = _D(run_backtest(candles=daily, **kw).metrics["sharpe"])
    # Same bar-by-bar returns, different bar size: ratio is sqrt(24).
    assert sd != 0 and abs(float(sh / sd) - 24 ** 0.5) < 0.01
