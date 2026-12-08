"""Event-style, long-only backtester for one symbol.

Timing rules (to avoid look-ahead bias):
  * the strategy's signal at bar t is acted on at the OPEN of bar t+1
  * stop-loss / take-profit are checked against bar t+1's low/high; if both
    could have hit in the same bar, the stop is assumed to hit first
  * a gap through a level fills at the open, not at the level
  * after a stop/target exit the bot waits for the signal to reset to 0
    before buying again, so it doesn't re-buy the very next morning
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from simplebot.metrics import compute_metrics
from simplebot.risk import RiskManager
from simplebot.strategies.base import Strategy


@dataclass
class Trade:
    entry_date: pd.Timestamp
    entry_price: float
    shares: int
    exit_date: pd.Timestamp | None = None
    exit_price: float | None = None
    exit_reason: str = ""
    commission: float = 0.0

    @property
    def pnl(self) -> float:
        if self.exit_price is None:
            return 0.0
        return (self.exit_price - self.entry_price) * self.shares - self.commission

    @property
    def return_pct(self) -> float:
        if self.exit_price is None:
            return 0.0
        cost = self.entry_price * self.shares
        return self.pnl / cost if cost else 0.0


@dataclass
class BacktestResult:
    equity: pd.DataFrame
    trades: list[Trade]
    metrics: dict
    signals: pd.DataFrame = field(repr=False)


class Backtester:
    def __init__(
        self,
        strategy: Strategy,
        risk: RiskManager | None = None,
        initial_capital: float = 10_000.0,
        commission: float = 0.001,
        slippage: float = 0.0005,
    ):
        if initial_capital <= 0:
            raise ValueError("initial_capital must be positive")
        self.strategy = strategy
        self.risk = risk or RiskManager()
        self.initial_capital = initial_capital
        self.commission = commission
        self.slippage = slippage

    def _buy_price(self, price: float) -> float:
        return price * (1 + self.slippage)

    def _sell_price(self, price: float) -> float:
        return price * (1 - self.slippage)

    def run(self, data: pd.DataFrame) -> BacktestResult:
        if len(data) < 2:
            raise ValueError("Need at least 2 bars to backtest")
        sig = self.strategy.generate_signals(data)
        signal = sig["signal"].fillna(0).astype(int).to_numpy()
        opens, highs = sig["open"].to_numpy(), sig["high"].to_numpy()
        lows, closes = sig["low"].to_numpy(), sig["close"].to_numpy()
        dates = sig.index

        cash = self.initial_capital
        shares = 0
        trade: Trade | None = None
        trades: list[Trade] = []
        peak = self.initial_capital
        halted = False
        cooldown = False
        rows = []

        def close_position(i: int, raw_price: float, reason: str) -> None:
            nonlocal cash, shares, trade
            assert trade is not None
            px = self._sell_price(raw_price)
            fee = px * shares * self.commission
            cash += px * shares - fee
            trade.exit_date, trade.exit_price, trade.exit_reason = dates[i], px, reason
            trade.commission += fee
            trades.append(trade)
            shares, trade = 0, None

        rows.append((dates[0], cash, 0, cash))
        for i in range(1, len(sig)):
            prev = signal[i - 1]
            if prev == 0:
                cooldown = False

            # 1) act on yesterday's signal at today's open
            if shares and prev == 0:
                close_position(i, opens[i], "signal")
            elif not shares and prev == 1 and not halted and not cooldown:
                px = self._buy_price(opens[i])
                equity = cash
                qty = self.risk.position_size(equity, px)
                qty = min(qty, int(cash / (px * (1 + self.commission))))
                if qty > 0:
                    fee = px * qty * self.commission
                    cash -= px * qty + fee
                    shares = qty
                    trade = Trade(dates[i], px, qty, commission=fee)

            # 2) protective exits inside the bar
            if shares and trade is not None:
                stop = self.risk.stop_price(trade.entry_price)
                target = self.risk.target_price(trade.entry_price)
                if opens[i] <= stop:
                    close_position(i, opens[i], "stop_gap")
                    cooldown = True
                elif lows[i] <= stop:
                    close_position(i, stop, "stop_loss")
                    cooldown = True
                elif opens[i] >= target:
                    close_position(i, opens[i], "target_gap")
                    cooldown = True
                elif highs[i] >= target:
                    close_position(i, target, "take_profit")
                    cooldown = True

            # 3) mark to market, then the drawdown circuit breaker
            equity = cash + shares * closes[i]
            peak = max(peak, equity)
            if not halted and self.risk.drawdown_breached(peak, equity):
                if shares:
                    close_position(i, closes[i], "max_drawdown")
                    equity = cash
                halted = True
            rows.append((dates[i], cash, shares, equity))

        if shares and trade is not None:  # close out at the end for clean stats
            close_position(len(sig) - 1, closes[-1], "end_of_data")
            rows[-1] = (dates[-1], cash, 0, cash)

        equity_df = pd.DataFrame(rows, columns=["date", "cash", "shares", "total"]).set_index("date")
        metrics = compute_metrics(equity_df["total"], trades, sig["close"])
        metrics["halted_by_drawdown"] = halted
        return BacktestResult(equity=equity_df, trades=trades, metrics=metrics, signals=sig)
