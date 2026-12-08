"""Write SYNTHETIC daily OHLCV CSVs for offline backtests (not real prices).

    python sample_data/generate.py            # DEMO.csv, DEMO2.csv, DEMO3.csv
"""

from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent


def synth(seed: int, days: int = 1000, drift: float = 0.0003, vol: float = 0.015) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    # Regime switching so trend and mean-reversion strategies both get something to do
    regime = np.repeat(rng.choice([-1, 1], size=days // 100 + 1), 100)[:days]
    rets = rng.normal(drift + regime * 0.0008, vol, days)
    close = 100 * np.exp(np.cumsum(rets))
    open_ = np.r_[close[0], close[:-1]] * np.exp(rng.normal(0, vol / 4, days))
    span = np.abs(rng.normal(0, vol / 2, days))
    high = np.maximum(open_, close) * (1 + span)
    low = np.minimum(open_, close) * (1 - span)
    volume = rng.integers(500_000, 3_000_000, days)
    idx = pd.bdate_range("2021-01-04", periods=days, name="date")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume}, index=idx
    ).round(4)


if __name__ == "__main__":
    for name, seed in (("DEMO", 1), ("DEMO2", 2), ("DEMO3", 3)):
        path = HERE / f"{name}.csv"
        synth(seed).to_csv(path)
        print(f"wrote {path}")
