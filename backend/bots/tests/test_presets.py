"""The five default indicator configurations."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.backtest import generate_synthetic_candles, run_backtest
from bots.presets import PRESETS, bot_fields
from bots.strategies import get_strategy
from bots.tasks import INTERVAL_SECONDS

User = get_user_model()


def test_five_unique_presets_with_valid_params():
    assert len(PRESETS) == 5
    assert len({p["key"] for p in PRESETS}) == 5
    for p in PRESETS:
        s = get_strategy(p["strategy_key"])
        assert s.validate_params(p["strategy_params"])  # raises if invalid
        assert p["interval"] in INTERVAL_SECONDS
        assert not p["allow_short"] or s.supports_short
        assert p["risk"]["stop_loss_pct"], f"{p['key']} has no stop-loss"


@pytest.mark.parametrize("preset", PRESETS, ids=lambda p: p["key"])
def test_every_preset_backtests(preset):
    f = bot_fields(preset["key"])
    hold = f["max_hold_minutes"]
    candles = generate_synthetic_candles(n=400, seed=7,
                                         step_seconds=INTERVAL_SECONDS[f["interval"]])
    r = run_backtest(
        strategy_key=f["strategy_key"], strategy_params=f["strategy_params"], symbol="BTC/USDT",
        candles=candles, allocation=Decimal("10000"),
        max_position_pct=Decimal(f["max_position_pct"]),
        stop_loss_pct=Decimal(f["stop_loss_pct"]),
        take_profit_pct=Decimal(f["take_profit_pct"]) if f["take_profit_pct"] else None,
        max_drawdown_pct=Decimal(f["max_drawdown_pct"]),
        allow_short=preset["allow_short"],
        max_hold_seconds=hold * 60 if hold else None,
    )
    assert r.mode == "SIMULATED" and len(r.equity_curve) == 400


@pytest.fixture
def client(db):
    from billing.models import get_or_create_subscription

    user = User.objects.create_user(email="presets@example.co.za", password="SecurePass1234!")
    sub = get_or_create_subscription(user)
    sub.tier = "trader"
    sub.save()
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_presets_endpoint(client):
    r = client.get("/api/v1/presets/")
    assert r.status_code == 200 and len(r.data) == 5
    assert r.data[-1]["strategy_name"] == "EMA Scalper"


@pytest.mark.parametrize("preset", PRESETS, ids=lambda p: p["key"])
@pytest.mark.parametrize("venue", ["paper", "binance_futures"])
def test_bot_created_from_each_preset(client, preset, venue):
    r = client.post("/api/v1/bots/", {"name": preset["name"], "venue": venue,
                                      "symbol": "BTC/USDT", "preset": preset["key"],
                                      "allow_short": preset["allow_short"]}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["strategy_key"] == preset["strategy_key"]
    assert r.data["interval"] == preset["interval"]
    assert r.data["execution_mode"] == "shadow"  # presets never skip demo


def test_explicit_fields_override_preset(client):
    r = client.post("/api/v1/bots/", {"name": "x", "venue": "paper", "symbol": "ETH/USDT",
                                      "preset": "trend_follower", "interval": "1d",
                                      "stop_loss_pct": "10"}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["interval"] == "1d" and r.data["stop_loss_pct"].startswith("10")
    assert r.data["strategy_params"] == {"fast_period": 50, "slow_period": 200}


def test_unknown_preset_rejected(client):
    r = client.post("/api/v1/bots/", {"name": "x", "venue": "paper", "preset": "moon"},
                    format="json")
    assert r.status_code == 400 and "preset" in r.data
