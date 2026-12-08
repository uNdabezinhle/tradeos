"""Trend following: long while the short moving average is above the long one."""

from __future__ import annotations

import pandas as pd

from simplebot.indicators import sma
from simplebot.strategies.base import Strategy


class SMAStrategy(Strategy):
    name = "SMA"

    def __init__(self, short_window: int = 20, long_window: int = 50):
        if short_window <= 0 or long_window <= 0:
            raise ValueError("Windows must be positive")
        if short_window >= long_window:
            raise ValueError("short_window must be smaller than long_window")
        self.short_window = short_window
        self.long_window = long_window

    @property
    def warmup(self) -> int:
        return self.long_window

    def generate_signals(self, data: pd.DataFrame) -> pd.DataFrame:
        out = data.copy()
        out["sma_short"] = sma(out["close"], self.short_window)
        out["sma_long"] = sma(out["close"], self.long_window)
        out["signal"] = (out["sma_short"] > out["sma_long"]).astype(int)
        out.loc[out["sma_long"].isna(), "signal"] = 0
        return out
