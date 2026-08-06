"""Parameter grid backtest — ranked + overfitting warning."""

from __future__ import annotations

from decimal import Decimal

from bots.backtest import generate_synthetic_candles, run_param_grid


def test_param_grid_ranks_and_warns():
    candles = generate_synthetic_candles(n=80, seed=3)
    result = run_param_grid(
        strategy_key="sma_crossover",
        base_params={},
        grid={"fast_period": [3, 5], "slow_period": [10, 15]},
        symbol="BTC/USDT",
        candles=candles,
        allocation=Decimal("10000"),
    )
    assert result["mode"] == "SIMULATED"
    assert "overfit" in result["overfitting_warning"].lower()
    assert result["count"] >= 1
    # Sorted by total_return_pct descending
    rets = [Decimal(r["metrics"]["total_return_pct"]) for r in result["results"]]
    assert rets == sorted(rets, reverse=True)
