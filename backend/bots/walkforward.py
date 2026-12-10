"""
Walk-forward validation (E6 extension).

A single backtest tells you how a strategy fit the past. Walk-forward asks the
harder question: if you had picked parameters on data up to some date, how did
they do on the data that came *after*?

The series is cut into folds. Each fold has an in-sample (IS) window, where
parameters are chosen (best of an optional grid), followed by an out-of-sample
(OOS) window, where those parameters are run blind:

    rolling:   [ IS 1 ][OOS 1]
                    [ IS 2 ][OOS 2]
                         [ IS 3 ][OOS 3]
    anchored:  [ IS 1      ][OOS 1]
               [ IS 2           ][OOS 2]

Every window starts from flat with fresh allocation, and earlier candles are
passed as warm-up history only (``run_backtest(trade_start=...)``), so no window
trades on data it couldn't have seen. Results are SIMULATED (FR-074).
"""

from __future__ import annotations

import itertools
from decimal import Decimal
from typing import Any

from bots.backtest import DISCLAIMER, run_backtest
from bots.strategies import get_strategy
from brokers.base import Candle

MIN_TRAIN_BARS = 30
MIN_TEST_BARS = 20
MAX_FOLDS = 10
MAX_COMBINATIONS = 20

OBJECTIVES = {
    "total_return": "total_return_pct",
    "sharpe": "sharpe",
}

WARNING = (
    "Walk-forward reduces, but does not remove, the risk of overfitting. "
    "Out-of-sample results are still simulated and are not a forecast. "
    "Validate in shadow mode before risking capital."
)


def fold_bounds(
    n: int, folds: int, in_sample_pct: Decimal, anchored: bool
) -> list[tuple[int, int, int]]:
    """Return ``(train_start, train_end, test_end)`` index triples.

    Each fold window is ``in_sample_pct`` % in-sample, the rest out-of-sample;
    windows step forward by one OOS length so OOS windows never overlap.
    """
    if not 2 <= folds <= MAX_FOLDS:
        raise ValueError(f"folds must be between 2 and {MAX_FOLDS}")
    if not Decimal("10") <= in_sample_pct <= Decimal("90"):
        raise ValueError("in_sample_pct must be between 10 and 90")
    ratio = in_sample_pct / (Decimal("100") - in_sample_pct)
    test_len = int(Decimal(n) / (Decimal(folds) + ratio))
    train_len = n - folds * test_len
    if test_len < MIN_TEST_BARS or train_len < MIN_TRAIN_BARS:
        raise ValueError(
            f"Not enough candles ({n}) for {folds} folds: each out-of-sample window "
            f"needs >= {MIN_TEST_BARS} bars and in-sample >= {MIN_TRAIN_BARS}. "
            "Use more bars or fewer folds."
        )
    bounds = []
    for i in range(folds):
        train_end = train_len + i * test_len
        test_end = n if i == folds - 1 else train_end + test_len
        train_start = 0 if anchored else i * test_len
        bounds.append((train_start, train_end, test_end))
    return bounds


def _combos(base: dict[str, Any], grid: dict[str, list[Any]] | None) -> list[dict[str, Any]]:
    if not grid:
        return [dict(base)]
    keys = list(grid.keys())
    out = []
    for values in itertools.product(*(grid[k] for k in keys)):
        out.append({**base, **dict(zip(keys, values, strict=True))})
        if len(out) >= MAX_COMBINATIONS:
            break
    return out


def _pct(x: Decimal) -> str:
    return str(x.quantize(Decimal("0.01")))


def run_walk_forward(
    *,
    strategy_key: str,
    base_params: dict[str, Any],
    candles: list[Candle],
    symbol: str,
    allocation: Decimal,
    grid: dict[str, list[Any]] | None = None,
    folds: int = 4,
    in_sample_pct: Decimal = Decimal("70"),
    anchored: bool = False,
    objective: str = "total_return",
    max_position_pct: Decimal = Decimal("25"),
    stop_loss_pct: Decimal | None = Decimal("5"),
    take_profit_pct: Decimal | None = None,
    max_drawdown_pct: Decimal = Decimal("20"),
    allow_short: bool = False,
    leverage: Decimal = Decimal("1"),
    funding_rate_8h: Decimal = Decimal("0"),
    max_hold_seconds: int | None = None,
) -> dict[str, Any]:
    if objective not in OBJECTIVES:
        raise ValueError(f"objective must be one of {sorted(OBJECTIVES)}")
    metric_key = OBJECTIVES[objective]
    strategy = get_strategy(strategy_key)
    candidates = []
    for params in _combos(base_params or {}, grid):
        try:
            candidates.append(strategy.validate_params(params))
        except (ValueError, TypeError):
            continue  # e.g. fast >= slow in a grid; skip like run_param_grid
    if not candidates:
        raise ValueError("No valid parameter combinations")

    risk_kwargs = {
        "max_position_pct": max_position_pct,
        "stop_loss_pct": stop_loss_pct,
        "take_profit_pct": take_profit_pct,
        "max_drawdown_pct": max_drawdown_pct,
        "allow_short": allow_short,
        "leverage": leverage,
        "funding_rate_8h": funding_rate_8h,
        "max_hold_seconds": max_hold_seconds,
    }

    def _run(params: dict[str, Any], end: int, start: int):
        return run_backtest(
            strategy_key=strategy_key,
            strategy_params=params,
            symbol=symbol,
            candles=candles[:end],
            allocation=allocation,
            trade_start=start,
            **risk_kwargs,
        )

    fold_rows: list[dict[str, Any]] = []
    is_returns: list[Decimal] = []
    oos_returns: list[Decimal] = []
    chosen_sets: set[str] = set()

    for idx, (train_start, train_end, test_end) in enumerate(
        fold_bounds(len(candles), folds, in_sample_pct, anchored), start=1
    ):
        best_params, best_is, best_score = None, None, None
        for params in candidates:
            res = _run(params, train_end, train_start)
            score = Decimal(str(res.metrics[metric_key]))
            if best_score is None or score > best_score:
                best_params, best_is, best_score = params, res, score
        assert best_params is not None and best_is is not None

        oos = _run(best_params, test_end, train_end)
        is_ret = Decimal(best_is.metrics["total_return_pct"])
        oos_ret = Decimal(oos.metrics["total_return_pct"])
        is_returns.append(is_ret)
        oos_returns.append(oos_ret)
        chosen_sets.add(repr(sorted(best_params.items())))

        fold_rows.append(
            {
                "fold": idx,
                "params": best_params,
                "in_sample": {
                    "from_ts": candles[train_start].ts,
                    "to_ts": candles[train_end - 1].ts,
                    "bars": train_end - train_start,
                    "metrics": best_is.metrics,
                },
                "out_of_sample": {
                    "from_ts": candles[train_end].ts,
                    "to_ts": candles[test_end - 1].ts,
                    "bars": test_end - train_end,
                    "metrics": oos.metrics,
                },
            }
        )

    n = Decimal(len(fold_rows))
    is_mean = sum(is_returns, Decimal("0")) / n
    oos_mean = sum(oos_returns, Decimal("0")) / n
    compounded = Decimal("1")
    for r in oos_returns:
        compounded *= Decimal("1") + r / Decimal("100")
    efficiency = (oos_mean / is_mean).quantize(Decimal("0.01")) if is_mean > 0 else None

    if oos_mean <= 0:
        verdict = "fail"
        verdict_text = (
            "Out-of-sample results are flat or negative: the in-sample edge did not hold."
        )
    elif efficiency is not None and efficiency < Decimal("0.5"):
        verdict = "warn"
        verdict_text = (
            "Out-of-sample kept less than half of the in-sample return: likely overfit."
        )
    else:
        verdict = "pass"
        verdict_text = (
            "Out-of-sample held up reasonably. Still simulated, not a forecast: "
            "run it in shadow mode next."
        )

    return {
        "mode": "SIMULATED",
        "disclaimer": DISCLAIMER,
        "overfitting_warning": WARNING,
        "config": {
            "strategy_key": strategy_key,
            "folds": len(fold_rows),
            "in_sample_pct": str(in_sample_pct),
            "anchored": anchored,
            "objective": objective,
            "combinations": len(candidates),
            "bars": len(candles),
        },
        "summary": {
            "in_sample_mean_return_pct": _pct(is_mean),
            "out_of_sample_mean_return_pct": _pct(oos_mean),
            "out_of_sample_compounded_return_pct": _pct((compounded - 1) * 100),
            "out_of_sample_positive_folds": sum(1 for r in oos_returns if r > 0),
            "walk_forward_efficiency": str(efficiency) if efficiency is not None else None,
            "distinct_param_sets": len(chosen_sets),
            "verdict": verdict,
            "verdict_text": verdict_text,
        },
        "folds": fold_rows,
    }
