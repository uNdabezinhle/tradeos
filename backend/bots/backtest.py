"""
Backtest runner — identical strategy + fill model as shadow (FR-071/072).

Results always labelled SIMULATED with mandatory disclaimer (FR-074).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from bots.risk import Intent, RiskContext, RiskManager, Signal
from bots.strategies import Candle as StrategyCandle
from bots.strategies import get_strategy
from brokers.base import Candle, Quote

DISCLAIMER = "Simulated results. Not indicative of future performance."


@dataclass
class BacktestTrade:
    side: str
    quantity: Decimal
    price: Decimal
    fee: Decimal
    reason: str
    ts: int
    equity_after: Decimal


@dataclass
class BacktestResult:
    mode: str = "SIMULATED"
    disclaimer: str = DISCLAIMER
    metrics: dict[str, Any] = field(default_factory=dict)
    equity_curve: list[dict[str, Any]] = field(default_factory=list)
    trades: list[dict[str, Any]] = field(default_factory=list)


def _to_strategy_candles(candles: list[Candle]) -> list[StrategyCandle]:
    return [
        StrategyCandle(c.open, c.high, c.low, c.close, c.volume, c.ts) for c in candles
    ]


def _quote_from_candle(symbol: str, c: Candle) -> Quote:
    mid = c.close
    spread = mid * Decimal("0.0002")
    if spread <= 0:
        spread = Decimal("0.01")
    return Quote(symbol=symbol, bid=mid - spread / 2, ask=mid + spread / 2, ts=c.ts)


def _paper_fill(
    side: str, quote: Quote, quantity: Decimal, fee_rate: Decimal
) -> tuple[Decimal, Decimal]:
    """Pessimistic fill: buy at ask+, sell at bid-; never better than touch (FR-037)."""
    if side == "buy":
        price = quote.ask
        if price < quote.ask:
            price = quote.ask
    else:
        price = quote.bid
        if price > quote.bid:
            price = quote.bid
    fee = (quantity * price * fee_rate).quantize(Decimal("0.00000001"))
    return price, fee


def run_backtest(
    *,
    strategy_key: str,
    strategy_params: dict[str, Any],
    symbol: str,
    candles: list[Candle],
    allocation: Decimal,
    max_position_pct: Decimal = Decimal("25"),
    stop_loss_pct: Decimal | None = Decimal("5"),
    take_profit_pct: Decimal | None = None,
    max_drawdown_pct: Decimal = Decimal("20"),
    fee_rate: Decimal = Decimal("0.001"),
    trade_start: int = 0,
) -> BacktestResult:
    """Simulate ``candles``. Bars before ``trade_start`` are history only: the
    strategy sees them (indicator warm-up) but nothing trades or is measured."""
    if len(candles) < 5:
        raise ValueError("Need at least 5 candles for a backtest")
    if not 0 <= trade_start < len(candles) - 1:
        raise ValueError("trade_start must leave at least 2 bars to trade")

    strategy = get_strategy(strategy_key)
    params = strategy.validate_params(strategy_params or {})
    risk = RiskManager()

    cash = allocation
    qty = Decimal("0")
    avg_entry = Decimal("0")
    peak = allocation
    equity_curve: list[dict[str, Any]] = []
    trade_rows: list[BacktestTrade] = []
    returns: list[float] = []
    prev_equity = float(allocation)
    wins = 0
    losses = 0
    fees_paid = Decimal("0")

    strat_all = _to_strategy_candles(candles)

    for i in range(trade_start, len(candles)):
        window = strat_all[: i + 1]
        c = candles[i]
        mark = c.close
        quote = _quote_from_candle(symbol, c)

        equity = cash + qty * mark
        peak = max(peak, equity)

        ctx = RiskContext(
            allocation=allocation,
            cash=cash,
            position_quantity=qty,
            average_entry=avg_entry,
            mark_price=mark,
            peak_equity=peak,
            equity=equity,
            max_position_pct=max_position_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            max_drawdown_pct=max_drawdown_pct,
        )
        signal: Signal = strategy.evaluate(window, params)
        decision = risk.evaluate(ctx, signal)

        # Adds to an open position are allowed, exactly like the shadow engine:
        # RiskManager caps total deployment via max_position_pct headroom.
        if decision.allowed and decision.intent == Intent.ENTER_LONG:
            notional = allocation * decision.size_pct
            if notional > 0 and mark > 0:
                order_qty = notional / mark
                fill_price, fee = _paper_fill("buy", quote, order_qty, fee_rate)
                cost = order_qty * fill_price + fee
                if cost <= cash:
                    cash -= cost
                    new_qty = qty + order_qty
                    avg_entry = (avg_entry * qty + fill_price * order_qty) / new_qty
                    qty = new_qty
                    fees_paid += fee
                    equity = cash + qty * mark
                    trade_rows.append(
                        BacktestTrade(
                            side="buy",
                            quantity=order_qty,
                            price=fill_price,
                            fee=fee,
                            reason=decision.reason,
                            ts=c.ts,
                            equity_after=equity,
                        )
                    )

        elif decision.allowed and decision.intent == Intent.EXIT_LONG and qty > 0:
            fill_price, fee = _paper_fill("sell", quote, qty, fee_rate)
            proceeds = qty * fill_price - fee
            pnl = (fill_price - avg_entry) * qty - fee
            if pnl >= 0:
                wins += 1
            else:
                losses += 1
            cash += proceeds
            fees_paid += fee
            trade_rows.append(
                BacktestTrade(
                    side="sell",
                    quantity=qty,
                    price=fill_price,
                    fee=fee,
                    reason=decision.reason,
                    ts=c.ts,
                    equity_after=cash,
                )
            )
            qty = Decimal("0")
            avg_entry = Decimal("0")
            equity = cash

        equity = cash + (qty * mark if qty > 0 else Decimal("0"))
        peak = max(peak, equity)
        eq_f = float(equity)
        if prev_equity > 0:
            returns.append((eq_f - prev_equity) / prev_equity)
        prev_equity = eq_f
        equity_curve.append(
            {"ts": c.ts, "equity": str(equity.quantize(Decimal("0.01")))}
        )

    final_equity = Decimal(equity_curve[-1]["equity"]) if equity_curve else allocation
    total_return_pct = (
        (final_equity - allocation) / allocation * Decimal("100")
        if allocation
        else Decimal("0")
    )

    max_dd = Decimal("0")
    run_peak = Decimal("0")
    for pt in equity_curve:
        e = Decimal(pt["equity"])
        run_peak = max(run_peak, e)
        if run_peak > 0:
            dd = (run_peak - e) / run_peak * Decimal("100")
            max_dd = max(max_dd, dd)

    sharpe = Decimal("0")
    if len(returns) > 1:
        mean_r = sum(returns) / len(returns)
        var = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
        std = math.sqrt(var) if var > 0 else 0.0
        if std > 0:
            sharpe = Decimal(str(round((mean_r / std) * math.sqrt(24 * 365), 4)))

    closed = wins + losses
    win_rate = (
        Decimal(wins) / Decimal(closed) * Decimal("100") if closed else Decimal("0")
    )

    return BacktestResult(
        mode="SIMULATED",
        disclaimer=DISCLAIMER,
        metrics={
            "total_return_pct": str(total_return_pct.quantize(Decimal("0.01"))),
            "sharpe": str(sharpe),
            "max_drawdown_pct": str(max_dd.quantize(Decimal("0.01"))),
            "win_rate_pct": str(win_rate.quantize(Decimal("0.01"))),
            "trades": len(trade_rows),
            "fees_paid": str(fees_paid.quantize(Decimal("0.01"))),
            "final_equity": str(final_equity),
        },
        equity_curve=equity_curve,
        trades=[
            {
                "side": t.side,
                "quantity": str(t.quantity),
                "price": str(t.price),
                "fee": str(t.fee),
                "signal_reason": t.reason,
                "ts": t.ts,
                "equity_after": str(t.equity_after),
            }
            for t in trade_rows
        ],
    )


def run_param_grid(
    *,
    strategy_key: str,
    base_params: dict[str, Any],
    grid: dict[str, list[Any]],
    symbol: str,
    candles: list[Candle],
    allocation: Decimal,
    max_position_pct: Decimal = Decimal("25"),
    stop_loss_pct: Decimal | None = Decimal("5"),
    take_profit_pct: Decimal | None = None,
    max_drawdown_pct: Decimal = Decimal("20"),
    max_combinations: int = 50,
) -> dict[str, Any]:
    """
    Grid over parameter ranges; results ranked by total return.
    Always includes overfitting warning (E6-03 / FR-074).
    """
    import itertools

    keys = list(grid.keys())
    value_lists = [grid[k] for k in keys]
    combos = list(itertools.product(*value_lists))[:max_combinations]
    ranked: list[dict[str, Any]] = []

    for combo in combos:
        params = {**base_params, **dict(zip(keys, combo, strict=True))}
        try:
            result = run_backtest(
                strategy_key=strategy_key,
                strategy_params=params,
                symbol=symbol,
                candles=candles,
                allocation=allocation,
                max_position_pct=max_position_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                max_drawdown_pct=max_drawdown_pct,
            )
        except ValueError:
            continue
        ranked.append(
            {
                "params": params,
                "metrics": result.metrics,
                "mode": result.mode,
            }
        )

    ranked.sort(
        key=lambda r: Decimal(r["metrics"].get("total_return_pct", "0")),
        reverse=True,
    )
    return {
        "mode": "SIMULATED",
        "disclaimer": DISCLAIMER,
        "overfitting_warning": (
            "Parameter grids can overfit historical noise. "
            "Ranked results are not a forecast. Prefer out-of-sample validation "
            "and shadow mode before risking capital."
        ),
        "count": len(ranked),
        "results": ranked,
    }


def generate_synthetic_candles(
    n: int = 500,
    start_price: Decimal = Decimal("50000"),
    seed: int = 42,
) -> list[Candle]:
    """Deterministic synthetic series for offline backtests without venue access."""
    rng = random.Random(seed)
    candles: list[Candle] = []
    price = start_price
    base_ts = 1_700_000_000
    for i in range(n):
        change = Decimal(str(rng.uniform(-0.015, 0.015)))
        open_p = price
        close_p = max(Decimal("1"), price * (Decimal("1") + change))
        high_p = max(open_p, close_p) * Decimal("1.002")
        low_p = min(open_p, close_p) * Decimal("0.998")
        candles.append(
            Candle(
                open=open_p.quantize(Decimal("0.01")),
                high=high_p.quantize(Decimal("0.01")),
                low=low_p.quantize(Decimal("0.01")),
                close=close_p.quantize(Decimal("0.01")),
                volume=Decimal(str(rng.uniform(10, 100))),
                ts=base_ts + i * 3600,
            )
        )
        price = close_p
    return candles
