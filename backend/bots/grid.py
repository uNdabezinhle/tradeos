"""Grid trading for sideways markets.

The range [lower, upper] is cut into ``levels`` intervals (arithmetic or
geometric spacing). Each line below the top is a buy line: when the price falls
through it, the bot buys one slot (budget ÷ levels) and holds that lot until
the price reaches the next line up, where it sells exactly that lot. Every
round trip earns about one grid spacing minus fees.

* Bounds are absolute (``lower_price`` / ``upper_price``) or, when left at 0,
  ``range_pct`` around the price when the grid starts.
* Budget = allocation × max_position_pct. Use 100% for a full grid.
* Below the range the bot stops buying and holds; above it everything has been
  sold. The bot's stop-loss / take-profit / drawdown limits still close the
  whole position, after which the grid starts empty.
* ``step()`` is pure and shared by live ticks and backtests, so both trade the
  same way.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal
from typing import Any

ZERO = Decimal("0")
Q = Decimal("0.00000001")


@dataclass
class Action:
    side: str  # "buy" | "sell"
    quantity: Decimal
    levels: list[int]
    reason: str


@dataclass
class StepResult:
    actions: list[Action] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)


def plan_prices(lower: Decimal, upper: Decimal, levels: int, geometric: bool) -> list[Decimal]:
    if geometric:
        ratio = (float(upper) / float(lower)) ** (1 / levels)
        return [Decimal(str(float(lower) * ratio ** i)).quantize(Q) for i in range(levels + 1)]
    step = (upper - lower) / levels
    return [(lower + step * i).quantize(Q) for i in range(levels + 1)]


def bounds(params: dict[str, Any], ref: Decimal) -> tuple[Decimal, Decimal]:
    lo = Decimal(str(params.get("lower_price") or 0))
    hi = Decimal(str(params.get("upper_price") or 0))
    if lo > 0 and hi > 0:
        return lo, hi
    pct = Decimal(str(params.get("range_pct", 8))) / 100
    return (ref * (1 - pct)).quantize(Q), (ref * (1 + pct)).quantize(Q)


def spacing_pct(params: dict[str, Any], ref: Decimal = Decimal("100")) -> Decimal:
    """Smallest gap between lines, as % of the lower line."""
    lo, hi = bounds(params, ref)
    prices = plan_prices(lo, hi, int(params["levels"]), bool(params.get("geometric")))
    return min((b - a) / a * 100 for a, b in zip(prices, prices[1:], strict=False))


def _signature(params: dict[str, Any], lo: Decimal, hi: Decimal) -> str:
    raw = json.dumps({"lo": str(lo), "hi": str(hi), "n": int(params["levels"]),
                      "g": bool(params.get("geometric"))}, sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def step(*, params: dict[str, Any], state: dict[str, Any], mark: Decimal,
         position_qty: Decimal, budget: Decimal, buy_cap: Decimal | None = None,
         buys_blocked: str | None = None) -> StepResult:
    """Decide this bar's buys and sells.

    ``budget`` is the grid's total quote budget; ``buy_cap`` the most quote the
    risk checks allow right now (None = no extra cap); ``buys_blocked`` a
    reason to buy nothing (e.g. the account risk guard).
    """
    st = dict(state or {})
    ref = Decimal(st["ref"]) if st.get("ref") else mark
    lo, hi = bounds(params, ref)
    sig = _signature(params, lo, hi)
    if st.get("sig") != sig:  # new or changed grid: re-anchor on today's price, start empty
        ref = mark
        lo, hi = bounds(params, ref)
        sig = _signature(params, lo, hi)
        st = {"ref": str(ref), "sig": sig, "lots": {}, "last_mark": str(mark), "cycles": 0}
    lots: dict[str, str] = dict(st.get("lots") or {})

    # Keep the book honest: lots can't exceed what the position really holds
    # (e.g. after a stop-loss closed everything).
    held = sum((Decimal(v) for v in lots.values()), ZERO)
    if position_qty <= 0:
        lots = {}
    elif held > position_qty * Decimal("1.0001") and held > 0:
        scale = position_qty / held
        lots = {k: str((Decimal(v) * scale).quantize(Q, rounding=ROUND_DOWN))
                for k, v in lots.items()}

    n = int(params["levels"])
    prices = plan_prices(lo, hi, n, bool(params.get("geometric")))
    last = Decimal(st.get("last_mark") or mark)
    per_level = budget / n
    out = StepResult()

    # Sells: each lot one line above where it was bought.
    sell_levels = sorted(int(k) for k in lots if mark >= prices[int(k) + 1])
    if sell_levels:
        qty = sum((Decimal(lots[str(i)]) for i in sell_levels), ZERO)
        qty = min(qty, position_qty)
        if qty > 0:
            out.actions.append(Action("sell", qty.quantize(Q, rounding=ROUND_DOWN), sell_levels,
                                      f"Grid sell {len(sell_levels)} lot(s) at line "
                                      f"{prices[sell_levels[-1] + 1]}"))
        for i in sell_levels:
            lots.pop(str(i), None)
        st["cycles"] = int(st.get("cycles", 0)) + len(sell_levels)

    # Buys: empty lines the price fell through since the last bar.
    crossed = [i for i in range(n) if str(i) not in lots and mark < prices[i] <= last]
    if crossed and not buys_blocked:
        quote = per_level * len(crossed)
        if buy_cap is not None and quote > buy_cap:
            fit = int(buy_cap // per_level) if per_level > 0 else 0
            crossed = sorted(crossed, reverse=True)[:fit]  # keep the highest lines
            quote = per_level * len(crossed)
        if crossed and mark > 0:
            each = (per_level / mark).quantize(Q, rounding=ROUND_DOWN)
            if each > 0:
                for i in crossed:
                    lots[str(i)] = str(each)
                out.actions.append(Action("buy", each * len(crossed), sorted(crossed),
                                          f"Grid buy {len(crossed)} lot(s) at line "
                                          f"{prices[max(crossed)]}"))
    elif crossed and buys_blocked:
        st["blocked"] = buys_blocked

    st["lots"] = lots
    st["last_mark"] = str(mark)
    st["lower"], st["upper"] = str(lo), str(hi)
    out.state = st
    return out


def describe(state: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Grid status for the API / app."""
    if not state or not state.get("lower"):
        return {"active": False}
    lo, hi = Decimal(state["lower"]), Decimal(state["upper"])
    prices = plan_prices(lo, hi, int(params["levels"]), bool(params.get("geometric")))
    lots = state.get("lots") or {}
    return {
        "active": True,
        "lower": str(lo), "upper": str(hi),
        "lines": [str(p) for p in prices],
        "holding_levels": sorted(int(k) for k in lots),
        "cycles": int(state.get("cycles", 0)),
        "last_mark": state.get("last_mark"),
    }


# ------------------------------------------------------------------ backtest
def simulate(*, params: dict[str, Any], candles, allocation: Decimal,
             max_position_pct: Decimal, stop_loss_pct: Decimal | None,
             take_profit_pct: Decimal | None, max_drawdown_pct: Decimal,
             fee_rate: Decimal, trade_start: int):
    """Backtest the grid with the same step() the engine uses (fills at close)."""
    from bots.backtest import DISCLAIMER, BacktestResult, periods_per_year

    budget = allocation * max_position_pct / 100
    state: dict[str, Any] = {}
    qty = avg = realised = fees = ZERO
    peak = allocation
    curve, trades, returns = [], [], []
    prev = float(allocation)
    cycles_won = cycles = 0
    lot_cost: dict[int, Decimal] = {}

    def equity(mark):
        return allocation + realised + (mark - avg) * qty

    for i in range(trade_start, len(candles)):
        c = candles[i]
        mark = c.close
        eq = equity(mark)
        peak = max(peak, eq)
        forced = None
        if qty > 0 and avg > 0:
            pnl_pct = (mark - avg) / avg * 100
            if stop_loss_pct is not None and pnl_pct <= -abs(stop_loss_pct):
                forced = f"Stop-loss triggered at {pnl_pct:.4f}%"
            elif take_profit_pct is not None and pnl_pct >= abs(take_profit_pct):
                forced = f"Take-profit triggered at {pnl_pct:.4f}%"
        if forced:
            fee = qty * mark * fee_rate
            realised += (mark - avg) * qty - fee
            fees += fee
            trades.append({"side": "sell", "quantity": str(qty), "price": str(mark),
                           "fee": str(fee), "signal_reason": forced, "ts": c.ts,
                           "equity_after": str(equity(mark))})
            qty = avg = ZERO
            lot_cost.clear()
            state["lots"] = {}
        else:
            dd = (peak - eq) / peak * 100 if peak > 0 else ZERO
            blocked = "drawdown limit" if dd >= abs(max_drawdown_pct) else None
            deployed = qty * avg
            res = step(params=params, state=state, mark=mark, position_qty=qty, budget=budget,
                       buy_cap=max(budget - deployed, ZERO), buys_blocked=blocked)
            state = res.state
            for a in res.actions:
                fee = a.quantity * mark * fee_rate
                fees += fee
                if a.side == "buy":
                    avg = (avg * qty + mark * a.quantity) / (qty + a.quantity)
                    qty += a.quantity
                    realised -= fee
                    for lvl in a.levels:
                        lot_cost[lvl] = mark
                else:
                    realised += (mark - avg) * a.quantity - fee
                    qty -= a.quantity
                    if qty <= Q:
                        qty, avg = ZERO, ZERO
                    for lvl in a.levels:
                        cycles += 1
                        if mark > lot_cost.pop(lvl, mark) * (1 + 2 * fee_rate):
                            cycles_won += 1
                trades.append({"side": a.side, "quantity": str(a.quantity), "price": str(mark),
                               "fee": str(fee), "signal_reason": a.reason, "ts": c.ts,
                               "equity_after": str(equity(mark))})
        eq = equity(mark)
        if prev > 0:
            returns.append((float(eq) - prev) / prev)
        prev = float(eq)
        curve.append({"ts": c.ts, "equity": str(eq.quantize(Decimal("0.01")))})

    final = Decimal(curve[-1]["equity"]) if curve else allocation
    ret = (final - allocation) / allocation * 100 if allocation else ZERO
    max_dd = run_peak = ZERO
    for p in curve:
        e = Decimal(p["equity"])
        run_peak = max(run_peak, e)
        if run_peak > 0:
            max_dd = max(max_dd, (run_peak - e) / run_peak * 100)
    sharpe = ZERO
    if len(returns) > 1:
        mean = sum(returns) / len(returns)
        var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        if var > 0:
            sharpe = Decimal(str(round(mean / math.sqrt(var) * math.sqrt(periods_per_year(candles)), 4)))
    return BacktestResult(
        mode="SIMULATED", disclaimer=DISCLAIMER,
        metrics={
            "total_return_pct": str(ret.quantize(Decimal("0.01"))),
            "sharpe": str(sharpe),
            "max_drawdown_pct": str(max_dd.quantize(Decimal("0.01"))),
            "win_rate_pct": str((Decimal(cycles_won) / cycles * 100).quantize(Decimal("0.01"))
                                if cycles else "0.00"),
            "trades": len(trades),
            "fees_paid": str(fees.quantize(Decimal("0.01"))),
            "funding_paid": "0.00", "short_entries": 0, "time_exits": 0,
            "allow_short": False, "leverage": "1",
            "final_equity": str(final),
            "grid_cycles": cycles,
            "grid_spacing_pct": str(spacing_pct(params, candles[trade_start].close)
                                    .quantize(Decimal("0.01"))),
        },
        equity_curve=curve, trades=trades,
    )
