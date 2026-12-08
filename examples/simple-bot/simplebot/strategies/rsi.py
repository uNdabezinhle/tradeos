"""Mean reversion: buy when RSI is oversold, sell when it becomes overbought."""

from __future__ import annotations

import pandas as pd

from simplebot.indicators import rsi
from simplebot.strategies.base import Strategy


class RSIStrategy(Strategy):
    name = "RSI"

    def __init__(self, rsi_period: int = 14, oversold: float = 30, overbought: float = 70):
        if not 0 < oversold < overbought < 100:
            raise ValueError("Need 0 < oversold < overbought < 100")
        self.rsi_period = rsi_period
        self.oversold = oversold
        self.overbought = overbought

    @property
    def warmup(self) -> int:
        return self.rsi_period + 1

    def generate_signals(self, data: pd.DataFrame) -> pd.DataFrame:
        out = data.copy()
        out["rsi"] = rsi(out["close"], self.rsi_period)
        entries = out["rsi"] < self.oversold
        exits = out["rsi"] > self.overbought
        out["signal"] = self.hold_between(entries, exits)
        return out
