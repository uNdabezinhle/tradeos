"""Performance metrics for an equity curve and a list of closed trades."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def max_drawdown(equity: pd.Series) -> float:
    """Largest peak-to-trough fall, as a positive fraction (0.2 = -20 %)."""
    if equity.empty:
        return 0.0
    dd = 1 - equity / equity.cummax()
    return float(dd.max())


def sharpe_ratio(equity: pd.Series, risk_free: float = 0.0, periods: int = TRADING_DAYS) -> float:
    rets = equity.pct_change().dropna()
    if len(rets) < 2 or rets.std() == 0:
        return 0.0
    excess = rets - risk_free / periods
    return float(excess.mean() / excess.std() * math.sqrt(periods))


def cagr(equity: pd.Series) -> float:
    if len(equity) < 2 or equity.iloc[0] <= 0:
        return 0.0
    days = (equity.index[-1] - equity.index[0]).days
    if days <= 0:
        return 0.0
    return float((equity.iloc[-1] / equity.iloc[0]) ** (365.25 / days) - 1)


def compute_metrics(equity: pd.Series, trades: Sequence, prices: pd.Series | None = None) -> dict:
    pnls = np.array([t.pnl for t in trades], dtype=float)
    wins, losses = pnls[pnls > 0], pnls[pnls <= 0]
    gross_loss = -losses.sum()
    start, end = float(equity.iloc[0]), float(equity.iloc[-1])

    metrics = {
        "start_equity": round(start, 2),
        "final_equity": round(end, 2),
        "total_return": round(end / start - 1, 4),
        "cagr": round(cagr(equity), 4),
        "sharpe": round(sharpe_ratio(equity), 2),
        "max_drawdown": round(max_drawdown(equity), 4),
        "num_trades": int(len(pnls)),
        "win_rate": round(float(len(wins) / len(pnls)), 4) if len(pnls) else 0.0,
        "profit_factor": round(float(wins.sum() / gross_loss), 2) if gross_loss > 0 else None,
        "avg_trade_pnl": round(float(pnls.mean()), 2) if len(pnls) else 0.0,
        "expectancy_pct": round(float(np.mean([t.return_pct for t in trades])), 4)
        if len(pnls)
        else 0.0,
    }
    if prices is not None and len(prices) > 1:
        # Benchmark: what simply holding the asset did over the same period
        metrics["buy_and_hold_return"] = round(float(prices.iloc[-1] / prices.iloc[0] - 1), 4)
    return metrics


def format_metrics(metrics: dict) -> str:
    pct = {"total_return", "cagr", "max_drawdown", "win_rate", "expectancy_pct", "buy_and_hold_return"}
    lines = []
    for k, v in metrics.items():
        if k in pct and isinstance(v, (int, float)):
            lines.append(f"  {k:<22} {v:>10.2%}")
        else:
            lines.append(f"  {k:<22} {v!s:>10}")
    return "\n".join(lines)
