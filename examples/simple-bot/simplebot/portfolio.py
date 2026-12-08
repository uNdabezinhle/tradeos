"""Mean-variance portfolio optimisation (long-only, fully invested).

Historical means are noisy estimates of future returns, so treat the output as
a starting point — not a forecast. Minimum-volatility weights are usually more
stable than maximum-Sharpe weights.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import scipy.optimize as sco

PERIODS = 252


class PortfolioOptimizer:
    def __init__(self, risk_free_rate: float = 0.02, max_weight: float = 1.0):
        self.risk_free_rate = risk_free_rate
        self.max_weight = max_weight

    @staticmethod
    def returns(prices: pd.DataFrame) -> pd.DataFrame:
        """Daily log returns from a frame of closes (one column per symbol)."""
        return np.log(prices / prices.shift(1)).dropna()

    def performance(self, weights: np.ndarray, returns: pd.DataFrame) -> tuple[float, float, float]:
        mu = returns.mean().to_numpy() * PERIODS
        cov = returns.cov().to_numpy() * PERIODS
        ret = float(weights @ mu)
        vol = float(np.sqrt(weights @ cov @ weights))
        sharpe = (ret - self.risk_free_rate) / vol if vol > 0 else 0.0
        return ret, vol, sharpe

    def _optimise(self, returns: pd.DataFrame, objective, extra=()) -> dict:
        n = returns.shape[1]
        if n * self.max_weight < 1:
            raise ValueError("max_weight too small to be fully invested")
        result = sco.minimize(
            objective,
            np.full(n, 1 / n),
            method="SLSQP",
            bounds=[(0.0, self.max_weight)] * n,
            constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}, *extra],
        )
        if not result.success:
            raise RuntimeError(f"Optimisation failed: {result.message}")
        w = np.clip(result.x, 0, None)
        w /= w.sum()
        ret, vol, sharpe = self.performance(w, returns)
        return {
            "weights": dict(zip(returns.columns, np.round(w, 4), strict=True)),
            "return": ret,
            "volatility": vol,
            "sharpe_ratio": sharpe,
        }

    def max_sharpe(self, returns: pd.DataFrame) -> dict:
        return self._optimise(returns, lambda w: -self.performance(w, returns)[2])

    def min_volatility(self, returns: pd.DataFrame, target_return: float | None = None) -> dict:
        extra = ()
        if target_return is not None:
            extra = ({"type": "eq", "fun": lambda w: self.performance(w, returns)[0] - target_return},)
        return self._optimise(returns, lambda w: self.performance(w, returns)[1], extra)

    def efficient_frontier(self, returns: pd.DataFrame, points: int = 20) -> pd.DataFrame:
        low = self.min_volatility(returns)["return"]
        high = float(returns.mean().max() * PERIODS)
        rows = []
        for target in np.linspace(low, high, points):
            try:
                p = self.min_volatility(returns, target_return=float(target))
            except RuntimeError:
                continue
            rows.append({k: p[k] for k in ("return", "volatility", "sharpe_ratio")})
        return pd.DataFrame(rows)
