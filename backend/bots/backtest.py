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

from bots.risk import (
    ENTRY_INTENTS,
    Intent,
    RiskContext,
    RiskManager,
    Signal,
    decide,
    flip_after_exit,
)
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


def periods_per_year(candles) -> float:
    """Bars per year from the candles' own spacing (median gap), so Sharpe is
    annualised correctly for 1m … 1d bars. Markets are treated as 24/7."""
    gaps = sorted(b.ts - a.ts for a, b in zip(candles, candles[1:], strict=False)
                  if b.ts > a.ts)
    step = gaps[len(gaps) // 2] if gaps else 3600
    return 365 * 86400 / step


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
    allow_short: bool = False,
    leverage: Decimal = Decimal("1"),
    funding_rate_8h: Decimal = Decimal("0"),
    max_hold_seconds: int | None = None,
    trailing_stop_pct: Decimal | None = None,
    breakeven_trigger_pct: Decimal | None = None,
    take_profit_ladder: list[dict[str, Any]] | None = None,
) -> BacktestResult:
    """Simulate ``candles``. Bars before ``trade_start`` are history only: the
    strategy sees them (indicator warm-up) but nothing trades or is measured.

    ``allow_short`` lets strategies that support it open shorts; ``leverage``
    scales the position cap; ``funding_rate_8h`` charges perpetual funding on
    open positions each bar (longs pay, shorts receive when positive)."""
    if len(candles) < 5:
        raise ValueError("Need at least 5 candles for a backtest")
    if not 0 <= trade_start < len(candles) - 1:
        raise ValueError("trade_start must leave at least 2 bars to trade")

    strategy = get_strategy(strategy_key)
    params = strategy.validate_params(strategy_params or {})
    if getattr(strategy, "uses_own_engine", False):
        from bots.grid import simulate

        return simulate(params=params, candles=candles, allocation=allocation,
                        max_position_pct=max_position_pct, stop_loss_pct=stop_loss_pct,
                        take_profit_pct=take_profit_pct, max_drawdown_pct=max_drawdown_pct,
                        fee_rate=fee_rate, trade_start=trade_start)
    risk = RiskManager()

    allow_short = bool(allow_short and strategy.supports_short)
    leverage = max(Decimal(str(leverage)), Decimal("1"))
    realised = Decimal("0")  # fees and funding included
    qty = Decimal("0")  # negative = short
    avg_entry = Decimal("0")
    peak = allocation
    equity_curve: list[dict[str, Any]] = []
    trade_rows: list[BacktestTrade] = []
    returns: list[float] = []
    prev_equity = float(allocation)
    wins = 0
    losses = 0
    fees_paid = Decimal("0")
    funding_paid = Decimal("0")
    short_entries = 0
    opened_ts: int | None = None
    time_exits = 0
    from bots.exits import clean_ladder

    ladder = tuple((Decimal(x["at_pct"]), Decimal(x["sell_pct"]))
                   for x in clean_ladder(take_profit_ladder or []))
    extreme: Decimal | None = None
    be_armed = False
    ladder_done: set[int] = set()
    initial_qty: Decimal | None = None

    strat_all = _to_strategy_candles(candles)

    def equity_at(mark: Decimal) -> Decimal:
        unrealised = (mark - avg_entry) * qty if qty != 0 else Decimal("0")
        return allocation + realised + unrealised

    for i in range(trade_start, len(candles)):
        window = strat_all[: i + 1]
        c = candles[i]
        mark = c.close
        quote = _quote_from_candle(symbol, c)

        if funding_rate_8h and qty != 0 and i > 0:
            bar_s = Decimal(max(c.ts - candles[i - 1].ts, 0))
            funding = -(qty * mark) * funding_rate_8h * bar_s / Decimal(8 * 3600)
            realised += funding
            funding_paid -= funding

        equity = equity_at(mark)
        peak = max(peak, equity)
        if qty != 0 and avg_entry > 0:
            extreme = max(extreme or avg_entry, mark) if qty > 0 else \
                min(extreme or avg_entry, mark)
            move = (mark - avg_entry) / avg_entry * 100
            if breakeven_trigger_pct and (move if qty > 0 else -move) >= breakeven_trigger_pct:
                be_armed = True

        ctx = RiskContext(
            allocation=allocation,
            cash=allocation + realised,
            position_quantity=qty,
            average_entry=avg_entry,
            mark_price=mark,
            peak_equity=peak,
            equity=equity,
            max_position_pct=max_position_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            max_drawdown_pct=max_drawdown_pct,
            leverage=leverage,
            held_seconds=(c.ts - opened_ts) if qty != 0 and opened_ts is not None else None,
            max_hold_seconds=max_hold_seconds,
            trailing_stop_pct=trailing_stop_pct,
            extreme_price=extreme if qty != 0 else None,
            breakeven_armed=be_armed,
            tp_ladder=ladder,
            ladder_done=frozenset(ladder_done),
            initial_quantity=initial_qty,
        )
        signal: Signal = strategy.evaluate(window, params)
        short_signal = (
            strategy.evaluate_short(window, params) if allow_short else None
        )
        decision = decide(risk, ctx, signal, short_signal, allow_short)

        # Adds to an open position are allowed, exactly like the shadow engine:
        # RiskManager caps total deployment via max_position_pct headroom.
        for _ in range(2):  # an exit may flip into the opposite side, like the engine
            if not decision.allowed or decision.intent == Intent.HOLD:
                break
            if decision.intent in ENTRY_INTENTS:
                short = decision.intent == Intent.ENTER_SHORT
                notional = allocation * decision.size_pct
                if notional <= 0 or mark <= 0:
                    break
                order_qty = notional / mark
                side = "sell" if short else "buy"
                fill_price, fee = _paper_fill(side, quote, order_qty, fee_rate)
                if not short and leverage == 1:
                    cash_free = allocation + realised - qty * avg_entry
                    if order_qty * fill_price + fee > cash_free:
                        break
                signed = -order_qty if short else order_qty
                if qty == 0:
                    opened_ts = c.ts
                    extreme, be_armed, ladder_done, initial_qty = (
                        fill_price, False, set(), order_qty)
                else:
                    initial_qty = (initial_qty or abs(qty)) + order_qty
                new_qty = qty + signed
                avg_entry = (avg_entry * abs(qty) + fill_price * order_qty) / abs(new_qty)
                qty = new_qty
                realised -= fee
                fees_paid += fee
                short_entries += 1 if short else 0
                trade_rows.append(BacktestTrade(
                    side=side, quantity=order_qty, price=fill_price, fee=fee,
                    reason=decision.reason, ts=c.ts, equity_after=equity_at(mark),
                ))
                break
            # exits
            if (decision.intent == Intent.EXIT_LONG and qty <= 0) or (
                decision.intent == Intent.EXIT_SHORT and qty >= 0
            ):
                break
            short = qty < 0
            close_qty = abs(qty)
            if decision.exit_fraction < 1:
                close_qty = (close_qty * decision.exit_fraction).quantize(Decimal("0.00000001"))
            side = "buy" if short else "sell"
            fill_price, fee = _paper_fill(side, quote, close_qty, fee_rate)
            direction = Decimal("-1") if short else Decimal("1")
            gross = (fill_price - avg_entry) * close_qty * direction
            pnl = gross - fee
            if pnl >= 0:
                wins += 1
            else:
                losses += 1
            realised += pnl
            fees_paid += fee
            if decision.reason.startswith("Time exit"):
                time_exits += 1
            if close_qty < abs(qty):
                qty = qty + close_qty if short else qty - close_qty
                if decision.ladder_step is not None:
                    ladder_done.add(decision.ladder_step)
            else:
                qty = Decimal("0")
                avg_entry = Decimal("0")
                opened_ts = None
                extreme, be_armed, ladder_done, initial_qty = None, False, set(), None
            trade_rows.append(BacktestTrade(
                side=side, quantity=close_qty, price=fill_price, fee=fee,
                reason=decision.reason, ts=c.ts, equity_after=equity_at(mark),
            ))
            if decision.override or not flip_after_exit(
                decision.intent, signal, short_signal, allow_short
            ):
                break
            ctx.position_quantity = qty
            ctx.average_entry = avg_entry
            ctx.equity = equity_at(mark)
            ctx.cash = allocation + realised
            decision = decide(risk, ctx, signal, short_signal, allow_short)

        equity = equity_at(mark)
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
            sharpe = Decimal(str(round((mean_r / std) * math.sqrt(periods_per_year(candles)), 4)))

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
            "funding_paid": str(funding_paid.quantize(Decimal("0.01"))),
            "short_entries": short_entries,
            "time_exits": time_exits,
            "allow_short": allow_short,
            "leverage": str(leverage),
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
    step_seconds: int = 3600,
) -> list[Candle]:
    """Deterministic synthetic series for offline backtests without venue access.

    Moves scale with the square root of the bar length (±1.5% per hour bar),
    so 1m bars move ~0.2% rather than an hourly-sized jump. Prices keep
    significant digits, so sub-dollar pairs (DOGE, PEPE) aren't rounded to 0.
    """
    rng = random.Random(seed)
    candles: list[Candle] = []
    price = start_price
    base_ts = 1_700_000_000
    vol = 0.015 * math.sqrt(step_seconds / 3600)
    wick = Decimal(str(round(0.002 * math.sqrt(step_seconds / 3600), 6)))
    # Quantum: 0.01 for prices ≥ 1 (unchanged), else ~6 significant digits.
    quantum = (
        Decimal("0.01") if start_price >= 1
        else Decimal(1).scaleb(start_price.adjusted() - 5)
    )
    floor = max(start_price * Decimal("0.01"), quantum)
    for i in range(n):
        change = Decimal(str(rng.uniform(-vol, vol)))
        open_p = price
        close_p = max(floor, price * (Decimal("1") + change))
        high_p = max(open_p, close_p) * (Decimal("1") + wick)
        low_p = min(open_p, close_p) * (Decimal("1") - wick)
        candles.append(
            Candle(
                open=open_p.quantize(quantum),
                high=high_p.quantize(quantum),
                low=low_p.quantize(quantum),
                close=close_p.quantize(quantum),
                volume=Decimal(str(rng.uniform(10, 100))),
                ts=base_ts + i * step_seconds,
            )
        )
        price = close_p
    return candles
