"""Records equity and trades while the bot runs, and writes reports."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from simplebot.metrics import format_metrics, max_drawdown, sharpe_ratio


class PerformanceTracker:
    def __init__(self, log_dir: str | Path = "logs"):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.equity_file = self.log_dir / "equity.csv"
        self.trades_file = self.log_dir / "trades.csv"

    def update_equity(self, when: datetime, equity: float) -> None:
        new = not self.equity_file.exists()
        with self.equity_file.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "equity"])
            w.writerow([when.isoformat(), f"{equity:.2f}"])

    def record_order(self, when: datetime, symbol: str, side: str, qty: float, info: dict) -> None:
        new = not self.trades_file.exists()
        with self.trades_file.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "symbol", "side", "qty", "info"])
            w.writerow([when.isoformat(), symbol, side, qty, json.dumps(info, default=str)])

    def equity_curve(self) -> pd.Series:
        if not self.equity_file.exists():
            return pd.Series(dtype=float)
        df = pd.read_csv(self.equity_file, parse_dates=["date"]).set_index("date")
        return df["equity"].astype(float)

    def peak_equity(self) -> float:
        eq = self.equity_curve()
        return float(eq.max()) if len(eq) else 0.0

    def report(self, path: str | Path | None = None) -> str:
        eq = self.equity_curve()
        if len(eq) < 2:
            text = "Not enough equity history for a report yet."
        else:
            stats = {
                "start_equity": round(float(eq.iloc[0]), 2),
                "final_equity": round(float(eq.iloc[-1]), 2),
                "total_return": round(float(eq.iloc[-1] / eq.iloc[0] - 1), 4),
                "max_drawdown": round(max_drawdown(eq), 4),
                "sharpe": round(sharpe_ratio(eq), 2),
                "observations": len(eq),
            }
            text = "Performance report\n" + format_metrics(stats)
        if path:
            Path(path).write_text(text + "\n")
        return text

    def plot(self, path: str | Path) -> Path | None:
        eq = self.equity_curve()
        if eq.empty:
            return None
        return plot_equity(eq, path, "Bot equity")


def plot_equity(equity: pd.Series, path: str | Path, title: str) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True, height_ratios=[3, 1])
    ax1.plot(equity.index, equity.values, lw=1.4)
    ax1.set_title(title)
    ax1.set_ylabel("Equity")
    ax1.grid(alpha=0.3)
    dd = -(1 - equity / equity.cummax())
    ax2.fill_between(dd.index, dd.values, 0, alpha=0.4)
    ax2.set_ylabel("Drawdown")
    ax2.grid(alpha=0.3)
    fig.tight_layout()
    out = Path(path)
    fig.savefig(out, dpi=120)
    plt.close(fig)
    return out
