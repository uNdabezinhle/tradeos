"""Strategy contract.

A strategy turns bars into a ``signal`` column holding the *target position*
decided at that bar's close:

    1 -> be long
    0 -> be flat

The backtester acts on a signal at the NEXT bar's open, so a strategy may use
everything up to and including the current close without look-ahead bias.
Long-only keeps the example honest and simple (no borrow costs, no shorting rules).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class Strategy(ABC):
    name: str = "base"

    @abstractmethod
    def generate_signals(self, data: pd.DataFrame) -> pd.DataFrame:
        """Return a copy of ``data`` with an int ``signal`` column (0 or 1)."""

    @property
    def warmup(self) -> int:
        """Bars needed before the first meaningful signal."""
        return 0

    @staticmethod
    def hold_between(entries: pd.Series, exits: pd.Series) -> pd.Series:
        """Turn entry/exit trigger booleans into a 0/1 position that is held
        from an entry until the next exit."""
        state = pd.Series(float("nan"), index=entries.index)
        state[exits.fillna(False).astype(bool)] = 0.0
        state[entries.fillna(False).astype(bool)] = 1.0  # entry wins on a tie
        return state.ffill().fillna(0.0).astype(int)

    def __repr__(self) -> str:
        params = ", ".join(f"{k}={v}" for k, v in vars(self).items() if not k.startswith("_"))
        return f"{type(self).__name__}({params})"
