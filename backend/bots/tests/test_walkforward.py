"""Walk-forward validation: fold geometry, no leakage, API."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.backtest import generate_synthetic_candles, run_backtest
from bots.walkforward import fold_bounds, run_walk_forward

User = get_user_model()

SMA_GRID = {"fast_period": [5, 10], "slow_period": [20, 30]}


# ------------------------------------------------------------------ fold geometry
def test_rolling_folds_tile_without_overlap():
    bounds = fold_bounds(1000, 4, Decimal("70"), anchored=False)
    assert len(bounds) == 4
    # OOS windows are contiguous and end at the last bar
    for (_, _, test_end), (_, next_train_end, _) in zip(bounds, bounds[1:], strict=False):
        assert test_end == next_train_end
    assert bounds[-1][2] == 1000
    # IS length is constant when rolling
    lengths = {train_end - train_start for train_start, train_end, _ in bounds}
    assert len(lengths) == 1


def test_anchored_folds_start_at_zero():
    bounds = fold_bounds(1000, 3, Decimal("60"), anchored=True)
    assert all(b[0] == 0 for b in bounds)
    assert bounds[0][1] < bounds[1][1] < bounds[2][1]


@pytest.mark.parametrize(
    "n,folds,pct",
    [(100, 6, Decimal("70")), (1000, 1, Decimal("70")), (1000, 4, Decimal("95"))],
)
def test_invalid_geometry_rejected(n, folds, pct):
    with pytest.raises(ValueError):
        fold_bounds(n, folds, pct, anchored=False)


# ------------------------------------------------------------------ trade_start
def test_trade_start_warms_up_without_trading():
    candles = generate_synthetic_candles(n=200, seed=5)
    res = run_backtest(
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        symbol="BTC/USDT",
        candles=candles,
        allocation=Decimal("10000"),
        trade_start=120,
    )
    assert len(res.equity_curve) == 80
    assert res.equity_curve[0]["ts"] == candles[120].ts
    assert all(t["ts"] >= candles[120].ts for t in res.trades)


def test_trade_start_validation():
    candles = generate_synthetic_candles(n=50)
    with pytest.raises(ValueError):
        run_backtest(
            strategy_key="sma_crossover",
            strategy_params={"fast_period": 5, "slow_period": 20},
            symbol="X",
            candles=candles,
            allocation=Decimal("1000"),
            trade_start=49,
        )


# ------------------------------------------------------------------ engine
def _wf(**kw):
    defaults = dict(
        strategy_key="sma_crossover",
        base_params={"fast_period": 5, "slow_period": 20},
        candles=generate_synthetic_candles(n=600, seed=11),
        symbol="BTC/USDT",
        allocation=Decimal("10000"),
    )
    return run_walk_forward(**(defaults | kw))


def test_walk_forward_shape_and_labels():
    out = _wf(grid=SMA_GRID, folds=4)
    assert out["mode"] == "SIMULATED"
    assert out["overfitting_warning"]
    assert len(out["folds"]) == 4
    assert out["config"]["combinations"] == 4
    summary = out["summary"]
    for key in (
        "in_sample_mean_return_pct",
        "out_of_sample_mean_return_pct",
        "out_of_sample_compounded_return_pct",
        "verdict",
    ):
        assert key in summary
    assert summary["verdict"] in {"pass", "warn", "fail"}


def test_out_of_sample_never_overlaps_its_in_sample():
    out = _wf(grid=SMA_GRID, folds=3)
    for fold in out["folds"]:
        assert fold["out_of_sample"]["from_ts"] > fold["in_sample"]["to_ts"]


def test_chosen_params_are_best_in_sample():
    """The params reported for a fold must be the IS winner on the objective."""
    candles = generate_synthetic_candles(n=600, seed=11)
    out = _wf(candles=candles, grid=SMA_GRID, folds=2, objective="total_return")
    fold = out["folds"][0]
    best = fold["in_sample"]["metrics"]["total_return_pct"]
    start = 0
    end = start + fold["in_sample"]["bars"]
    for fast in SMA_GRID["fast_period"]:
        for slow in SMA_GRID["slow_period"]:
            r = run_backtest(
                strategy_key="sma_crossover",
                strategy_params={"fast_period": fast, "slow_period": slow},
                symbol="BTC/USDT",
                candles=candles[:end],
                allocation=Decimal("10000"),
                trade_start=start,
            )
            assert Decimal(r.metrics["total_return_pct"]) <= Decimal(best)


def test_invalid_grid_combos_are_skipped():
    out = _wf(grid={"fast_period": [5, 50], "slow_period": [20]}, folds=2)
    assert out["config"]["combinations"] == 1  # 50/20 is invalid (fast >= slow)


def test_no_valid_combos_raises():
    with pytest.raises(ValueError):
        _wf(grid={"fast_period": [50], "slow_period": [20]}, folds=2)


def test_without_grid_uses_base_params_every_fold():
    out = _wf(folds=3)
    assert {repr(f["params"]) for f in out["folds"]} == {
        repr({"fast_period": 5, "slow_period": 20})
    }
    assert out["summary"]["distinct_param_sets"] == 1


def test_runs_in_reasonable_time():
    t0 = time.perf_counter()
    _wf(grid=SMA_GRID, folds=4, candles=generate_synthetic_candles(n=1000, seed=2))
    assert time.perf_counter() - t0 < 30


# ------------------------------------------------------------------ API
@pytest.fixture
def client(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.DEBUG = True
    user = User.objects.create_user(email="wf@example.co.za", password="SecurePass1234!")
    c = APIClient()
    # force_authenticate: repeated logins would trip the shared login throttle
    c.force_authenticate(user)
    return c


@pytest.mark.django_db
def test_walk_forward_api(client):
    resp = client.post(
        "/api/v1/backtest/walk-forward/",
        {
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "grid": SMA_GRID,
            "bars": 400,
            "folds": 3,
        },
        format="json",
    )
    assert resp.status_code == 200, resp.data
    assert resp.data["mode"] == "SIMULATED"
    assert resp.data["status"] == "complete"
    assert len(resp.data["folds"]) == 3


@pytest.mark.django_db
@pytest.mark.parametrize(
    "body",
    [
        {"strategy_key": "nope"},
        {"strategy_key": "sma_crossover", "bars": 100, "folds": 8},
        {"strategy_key": "sma_crossover", "grid": {"fast_period": []}},
        {"strategy_key": "sma_crossover", "objective": "luck"},
        {"strategy_key": "sma_crossover", "bars": 99999},
    ],
)
def test_walk_forward_api_validation(client, body):
    resp = client.post("/api/v1/backtest/walk-forward/", body, format="json")
    assert resp.status_code == 400


@pytest.mark.django_db
def test_walk_forward_requires_auth():
    resp = APIClient().post("/api/v1/backtest/walk-forward/", {}, format="json")
    assert resp.status_code == 401
