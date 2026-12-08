"""
Shadow-vs-backtest drift report.

Replays a bot's own strategy, params and risk settings over the same candles
its shadow run lived through, then compares what the backtest says should
have happened with what the shadow engine actually recorded.

A large gap is an early warning that backtests are flattering the strategy:
partial (still-forming) candles, missed ticks, or fills worse than the model.
The replay needs real historical candles, so only venues with a history
endpoint are supported.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from bots.backtest import run_backtest
from bots.tasks import INTERVAL_SECONDS
from brokers.base import Candle

REPLAYABLE_VENUES = {"binance"}
WARMUP_BARS = 220  # engine fetches 220 candles per tick
MAX_FETCH = 1000  # venue limit per request
DEFAULT_DAYS = 30
MAX_DAYS = 90


class DriftUnavailable(Exception):
    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ShadowTrade:
    side: str
    price: Decimal
    quantity: Decimal
    ts: int


def _pct(x: Decimal) -> str:
    return str(x.quantize(Decimal("0.01")))


def match_trades(
    backtest: list[dict[str, Any]], shadow: list[ShadowTrade], tolerance_s: int
) -> tuple[list[tuple[dict[str, Any], ShadowTrade]], list[dict[str, Any]], list[ShadowTrade]]:
    """Greedy one-to-one match on side and time (shadow may act up to
    ``tolerance_s`` before or after the backtest candle)."""
    remaining = sorted(shadow, key=lambda t: t.ts)
    matched, bt_only = [], []
    for bt in sorted(backtest, key=lambda t: t["ts"]):
        best = None
        for s in remaining:
            if s.side == bt["side"] and abs(s.ts - bt["ts"]) <= tolerance_s:
                if best is None or abs(s.ts - bt["ts"]) < abs(best.ts - bt["ts"]):
                    best = s
        if best is None:
            bt_only.append(bt)
        else:
            matched.append((bt, best))
            remaining.remove(best)
    return matched, bt_only, remaining


def compute_drift(
    *,
    strategy_key: str,
    strategy_params: dict[str, Any],
    symbol: str,
    interval: str,
    allocation: Decimal,
    max_position_pct: Decimal,
    stop_loss_pct: Decimal | None,
    take_profit_pct: Decimal | None,
    max_drawdown_pct: Decimal,
    candles: list[Candle],
    window_start_ts: int,
    shadow_trades: list[ShadowTrade],
    shadow_start_equity: Decimal,
    shadow_end_equity: Decimal,
    open_position_at_start: bool = False,
) -> dict[str, Any]:
    """Pure comparison; no I/O. ``candles`` must be closed bars that include
    warm-up history before ``window_start_ts``."""
    step = INTERVAL_SECONDS.get(interval, 3600)
    trade_start = next((i for i, c in enumerate(candles) if c.ts >= window_start_ts), None)
    if trade_start is None or trade_start > len(candles) - 2:
        raise DriftUnavailable("Not enough closed candles in the window yet.", "too_short")

    bt = run_backtest(
        strategy_key=strategy_key,
        strategy_params=strategy_params,
        symbol=symbol,
        candles=candles,
        allocation=allocation,
        max_position_pct=max_position_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        max_drawdown_pct=max_drawdown_pct,
        trade_start=trade_start,
    )
    bt_return = Decimal(bt.metrics["total_return_pct"])
    shadow_return = (
        (shadow_end_equity - shadow_start_equity) / shadow_start_equity * Decimal("100")
        if shadow_start_equity > 0
        else Decimal("0")
    )
    gap = shadow_return - bt_return

    tolerance = 2 * step
    matched, bt_only, shadow_only = match_trades(bt.trades, shadow_trades, tolerance)
    denom = max(len(bt.trades), len(shadow_trades))
    match_rate = Decimal(len(matched)) / Decimal(denom) if denom else Decimal("1")

    # Execution cost vs model, in basis points; positive = shadow did worse
    costs = []
    for b, s in matched:
        bp = Decimal(b["price"])
        if bp > 0:
            diff = (s.price - bp) / bp * Decimal("10000")
            costs.append(diff if s.side == "buy" else -diff)
    avg_cost_bps = sum(costs, Decimal("0")) / Decimal(len(costs)) if costs else None

    causes = []
    if shadow_only:
        causes.append(
            f"{len(shadow_only)} shadow trade(s) the backtest didn't make: often a signal "
            "on a candle that was still forming when the bot ticked."
        )
    if bt_only:
        causes.append(
            f"{len(bt_only)} backtest trade(s) the shadow run missed: check for paused "
            "periods, errors or skipped ticks."
        )
    if avg_cost_bps is not None and avg_cost_bps > Decimal("10"):
        causes.append(
            f"Shadow fills averaged {avg_cost_bps:.1f} bps worse than the backtest model."
        )
    if open_position_at_start:
        causes.append(
            "The bot already held a position when the window started; the replay starts "
            "flat. Widen the window to the bot's start for a cleaner comparison."
        )

    abs_gap = abs(gap)
    if abs_gap < 1 and match_rate >= Decimal("0.8"):
        verdict, text = "aligned", "Shadow results track the backtest closely."
    elif abs_gap < 3 or match_rate >= Decimal("0.5"):
        verdict, text = "minor", "Some drift between shadow and backtest. Review the causes."
    else:
        verdict, text = (
            "significant",
            "Shadow results differ materially from the backtest: treat backtest "
            "numbers for this bot with caution.",
        )

    return {
        "mode": "SIMULATED",
        "window": {
            "from_ts": candles[trade_start].ts,
            "to_ts": candles[-1].ts,
            "bars": len(candles) - trade_start,
            "interval": interval,
        },
        "shadow": {
            "return_pct": _pct(shadow_return),
            "trades": len(shadow_trades),
            "start_equity": str(shadow_start_equity),
            "end_equity": str(shadow_end_equity),
        },
        "backtest": {
            "return_pct": bt.metrics["total_return_pct"],
            "trades": len(bt.trades),
            "metrics": bt.metrics,
        },
        "drift": {
            "return_gap_pct": _pct(gap),
            "matched_trades": len(matched),
            "shadow_only_trades": len(shadow_only),
            "backtest_only_trades": len(bt_only),
            "match_rate_pct": _pct(match_rate * 100),
            "avg_execution_cost_bps": _pct(avg_cost_bps) if avg_cost_bps is not None else None,
            "verdict": verdict,
            "verdict_text": text,
            "likely_causes": causes,
        },
        "trades": {
            "matched": [
                {
                    "side": s.side,
                    "backtest_ts": b["ts"],
                    "shadow_ts": s.ts,
                    "backtest_price": b["price"],
                    "shadow_price": str(s.price),
                }
                for b, s in matched
            ],
            "shadow_only": [
                {"side": s.side, "ts": s.ts, "price": str(s.price)} for s in shadow_only
            ],
            "backtest_only": [
                {"side": b["side"], "ts": b["ts"], "price": b["price"]} for b in bt_only
            ],
        },
    }


def build_drift_report(bot, days: int = DEFAULT_DAYS, now: datetime | None = None, fetch=None):
    """Gather the bot's shadow record and venue candles, then ``compute_drift``.

    ``fetch(symbol, interval, limit)`` returns candles; defaults to the bot's
    venue adapter in shadow mode.
    """
    from django.utils import timezone

    from bots.models import Bot, EquitySnapshot, Trade

    if bot.execution_mode == Bot.ExecutionMode.LIVE:
        raise DriftUnavailable("Drift reports are for shadow bots.", "not_shadow")
    if bot.venue not in REPLAYABLE_VENUES:
        raise DriftUnavailable(
            f"Replay needs real historical candles; venue '{bot.venue}' doesn't provide "
            f"them yet (supported: {', '.join(sorted(REPLAYABLE_VENUES))}).",
            "venue_unsupported",
        )
    days = max(1, min(int(days), MAX_DAYS))
    now = now or timezone.now()
    step = INTERVAL_SECONDS.get(bot.interval, 3600)

    first_snap = bot.equity_snapshots.order_by("taken_at").first()
    if first_snap is None:
        raise DriftUnavailable("The bot has no shadow history yet.", "no_history")

    # Window: from the bot's first snapshot (it started flat) unless that is older
    # than `days` or than what one candle request can cover.
    earliest_by_fetch = now - timedelta(seconds=step * (MAX_FETCH - WARMUP_BARS))
    window_start = max(first_snap.taken_at, now - timedelta(days=days), earliest_by_fetch)
    window_start_ts = int(window_start.timestamp())

    bars_needed = int((now - window_start).total_seconds() // step) + WARMUP_BARS + 2
    limit = min(MAX_FETCH, bars_needed)

    if fetch is None:
        import asyncio

        from brokers.registry import build_adapter

        adapter = build_adapter(bot.venue, "shadow")

        def _venue_fetch(symbol, interval, n):
            return asyncio.run(adapter.get_candles(symbol, interval, limit=n))

        fetch = _venue_fetch

    candles = list(fetch(bot.symbol, bot.interval, limit))
    now_ts = int(now.timestamp())
    candles = [c for c in candles if c.ts + step <= now_ts]  # closed bars only

    snaps = list(
        EquitySnapshot.objects.filter(bot=bot, taken_at__gte=window_start).order_by("taken_at")
    )
    if len(snaps) < 2:
        raise DriftUnavailable("Need at least two equity snapshots in the window.", "too_short")

    trades = Trade.objects.filter(bot=bot, executed_at__gte=window_start).order_by("executed_at")
    shadow_trades = [
        ShadowTrade(t.side, t.price, t.quantity, int(t.executed_at.timestamp())) for t in trades
    ]
    held_before = Decimal("0")
    for t in Trade.objects.filter(bot=bot, executed_at__lt=window_start):
        held_before += t.quantity if t.side == "buy" else -t.quantity

    report = compute_drift(
        strategy_key=bot.strategy_key,
        strategy_params=bot.strategy_params or {},
        symbol=bot.symbol,
        interval=bot.interval,
        allocation=bot.allocation,
        max_position_pct=bot.max_position_pct,
        stop_loss_pct=bot.stop_loss_pct,
        take_profit_pct=bot.take_profit_pct,
        max_drawdown_pct=bot.max_drawdown_pct,
        candles=candles,
        window_start_ts=window_start_ts,
        shadow_trades=shadow_trades,
        shadow_start_equity=snaps[0].equity,
        shadow_end_equity=snaps[-1].equity,
        open_position_at_start=held_before > 0,
    )
    report["bot_id"] = str(bot.id)
    report["disclaimer"] = (
        "Comparison of simulated results. Shadow mode places no real orders."
    )
    return report
