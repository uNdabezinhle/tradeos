"""Backtest optimizer: search space, PBO, walk-forward, verdicts, API."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots import optimizer as O
from bots.backtest import generate_synthetic_candles
from brokers.base import Candle

User = get_user_model()
D = Decimal


def trending(n=800):
    """Long, smooth swings: a trend follower genuinely works here."""
    import math
    out = []
    for i in range(n):
        price = 100 * (1 + 0.0005 * i) * (1 + 0.15 * math.sin(i / 25))
        p = D(str(round(price, 4)))
        out.append(Candle(p, p * D("1.002"), p * D("0.998"), p, D("10"), i * 3600))
    return out


def test_auto_space_from_schema():
    space = O.build_space("sma_crossover", {"fast_period": 10, "slow_period": 30}, None, False)
    assert set(space) == {"fast_period", "slow_period"}
    assert 10 in space["fast_period"] and min(space["fast_period"]) >= 5
    assert max(space["slow_period"]) <= 60
    space = O.build_space("sma_crossover", {}, {"fast_period": {"min": 5, "max": 15, "steps": 3}},
                          True)
    assert space["fast_period"] == [5, 10, 15] and "risk:stop_loss_pct" in space


def test_space_errors():
    with pytest.raises(O.OptimizeError, match="Unknown parameter"):
        O.build_space("sma_crossover", {}, {"nope": [1, 2]}, False)
    with pytest.raises(O.OptimizeError, match="no numeric"):
        O.build_space("custom_rules", {}, None, False)
    assert "risk:take_profit_pct" in O.build_space("custom_rules", {}, None, True)


def test_candidates_grid_vs_random():
    space = {"a": [1, 2, 3], "b": [1, 2]}
    assert len(O.candidates(space, 10)) == 6
    big = {"a": list(range(20)), "b": list(range(20))}
    sample = O.candidates(big, 30, seed=1)
    assert len(sample) == 30 and len({tuple(c.values()) for c in sample}) == 30
    assert sample == O.candidates(big, 30, seed=1)  # reproducible


def test_pbo_extremes():
    # One candidate is best in every block: never overfit.
    consistent = [[0.02] * 8, [0.01] * 8, [0.0] * 8, [-0.01] * 8]
    assert O.pbo(consistent) == 0.0
    # Winners alternate: whoever wins in-sample loses out of sample.
    flip = [[0.05, -0.05] * 4, [-0.05, 0.05] * 4, [0.0] * 8]
    assert O.pbo(flip) > 0.5
    assert O.pbo([[0.1] * 8]) is None


def test_random_walk_is_flagged():
    r = O.optimize(strategy_key="sma_crossover", base_params={},
                   candles=generate_synthetic_candles(1000), symbol="BTC/USDT", trials=30,
                   min_trades=3)
    assert r["verdict"] in ("likely_overfit", "fragile")
    assert r["diagnostics"]["pbo"] is not None and r["tested"] >= 25
    assert r["baseline"]["is_baseline"] is True


def test_real_trend_beats_noise():
    r = O.optimize(strategy_key="sma_crossover", base_params={}, candles=trending(),
                   symbol="BTC/USDT", trials=20, min_trades=1, objective="calmar")
    assert r["best"]["score"] > 0
    wf = r["diagnostics"]["walk_forward"]
    assert wf and wf["oos_return_pct_total"] > 0


def test_constraints_can_leave_nothing():
    r = O.optimize(strategy_key="sma_crossover", base_params={},
                   candles=generate_synthetic_candles(400), symbol="BTC/USDT", trials=10,
                   min_trades=10_000)
    assert r["verdict"] == "no_viable" and r["best"] is None and r["top"]


def test_validation():
    c = generate_synthetic_candles(400)
    with pytest.raises(O.OptimizeError):
        O.optimize(strategy_key="sma_crossover", base_params={}, candles=c, symbol="X",
                   objective="luck")
    with pytest.raises(O.OptimizeError):
        O.optimize(strategy_key="sma_crossover", base_params={}, candles=c[:100], symbol="X")


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="alice@example.co.za", password="SecurePass1234!")


def test_api(alice, settings):
    settings.DEBUG = True
    c = APIClient()
    c.force_authenticate(alice)
    r = c.post("/api/v1/backtest/optimize/", {"strategy_key": "rsi_mean_reversion",
                                             "bars": 600, "trials": 12, "min_trades": 1,
                                             "include_risk": True}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["mode"] == "SIMULATED" and r.data["verdict"] in (
        "robust", "fragile", "likely_overfit", "no_viable")
    for bad in ({"strategy_key": "nope"}, {"strategy_key": "sma_crossover", "bars": 50},
                {"strategy_key": "sma_crossover", "trials": 999},
                {"strategy_key": "sma_crossover", "objective": "x"},
                {"strategy_key": "custom_rules", "strategy_params": {"rules": {
                    "long_entry": {"all": [{"left": {"ind": "close"}, "op": ">",
                                            "right": {"value": 1}}]}}}}):
        assert c.post("/api/v1/backtest/optimize/", bad, format="json").status_code == 400
