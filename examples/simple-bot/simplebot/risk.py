"""Risk rules shared by the backtester and the live/paper bot."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class RiskManager:
    """
    max_position_size   largest single position, as a fraction of equity
    max_total_position  largest combined exposure across symbols, fraction of equity
    risk_per_trade      equity you accept losing if the stop is hit
    stop_loss_pct       stop distance below entry (0.02 = 2 %)
    take_profit_pct     target distance above entry
    max_drawdown        stop trading once equity falls this far below its peak
    """

    max_position_size: float = 0.10
    max_total_position: float = 0.30
    risk_per_trade: float = 0.01
    stop_loss_pct: float = 0.02
    take_profit_pct: float = 0.04
    max_drawdown: float = 0.25

    def __post_init__(self) -> None:
        for name in ("max_position_size", "max_total_position", "risk_per_trade", "max_drawdown"):
            v = getattr(self, name)
            if not 0 < v <= 1:
                raise ValueError(f"{name} must be in (0, 1], got {v}")
        if not 0 < self.stop_loss_pct < 1:
            raise ValueError("stop_loss_pct must be in (0, 1)")
        if self.take_profit_pct <= 0:
            raise ValueError("take_profit_pct must be positive")

    def position_size(self, equity: float, price: float, current_exposure: float = 0.0) -> int:
        """Whole shares to buy, honouring the per-trade risk, per-position cap
        and the remaining total-exposure budget."""
        if equity <= 0 or price <= 0:
            return 0
        by_risk = (equity * self.risk_per_trade) / (price * self.stop_loss_pct)
        by_cap = (equity * self.max_position_size) / price
        budget = max(0.0, equity * self.max_total_position - current_exposure)
        by_budget = budget / price
        return max(0, math.floor(min(by_risk, by_cap, by_budget)))

    def stop_price(self, entry: float) -> float:
        return entry * (1 - self.stop_loss_pct)

    def target_price(self, entry: float) -> float:
        return entry * (1 + self.take_profit_pct)

    def drawdown_breached(self, peak_equity: float, equity: float) -> bool:
        if peak_equity <= 0:
            return False
        return (peak_equity - equity) / peak_equity >= self.max_drawdown
