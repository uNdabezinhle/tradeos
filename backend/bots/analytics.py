"""
Per-bot performance analytics (dashboard) and a cross-bot comparison.

Built only from what the engine records: equity snapshots (one per tick),
trades and risk rejections. Shadow/simulated numbers come from simulated
fills and are labelled as such.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Sum
from django.utils import timezone

from bots.models import Bot, EquitySnapshot, RiskRejection, Trade
from bots.tasks import INTERVAL_SECONDS as CANDLE_SECONDS

RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30),
          "90d": timedelta(days=90), "all": None}
MAX_CURVE_POINTS = 300
ZERO = Decimal("0")


def _q(x: Decimal, places: str = "0.01") -> str:
    return str(x.quantize(Decimal(places)))


def _pct(num: Decimal, den: Decimal) -> Decimal:
    return num / den * 100 if den else ZERO


def range_start(range_key: str, now: datetime | None = None) -> datetime | None:
    if range_key not in RANGES:
        raise ValueError(f"range must be one of {', '.join(RANGES)}")
    delta = RANGES[range_key]
    return None if delta is None else (now or timezone.now()) - delta


# ---------------------------------------------------------------------- equity
def max_drawdown_pct(values: list[Decimal]) -> Decimal:
    peak, worst = ZERO, ZERO
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            worst = max(worst, (peak - v) / peak * 100)
    return worst


def risk_ratios(values: list[Decimal], periods_per_year: float) -> dict[str, Decimal | None]:
    """Annualised volatility, Sharpe and Sortino from per-tick equity returns."""
    rets = [
        float((b - a) / a) for a, b in zip(values, values[1:], strict=False) if a > 0
    ]
    if len(rets) < 2:
        return {"volatility_pct": None, "sharpe": None, "sortino": None}
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    std = math.sqrt(var)
    down = [min(0.0, r) for r in rets]
    dstd = math.sqrt(sum(d * d for d in down) / len(down))
    ann = math.sqrt(periods_per_year)
    return {
        "volatility_pct": Decimal(str(round(std * ann * 100, 2))),
        "sharpe": Decimal(str(round(mean / std * ann, 2))) if std > 0 else None,
        "sortino": Decimal(str(round(mean / dstd * ann, 2))) if dstd > 0 else None,
    }


def downsample(points: list, limit: int = MAX_CURVE_POINTS) -> list:
    """Keep at most ``limit`` evenly spaced points, always including the last."""
    if len(points) <= limit:
        return points
    step = len(points) / limit
    out = [points[int(i * step)] for i in range(limit - 1)]
    out.append(points[-1])
    return out


# ---------------------------------------------------------------------- trades
@dataclass
class RoundTrip:
    opened_at: datetime
    closed_at: datetime
    entries: int
    pnl: Decimal
    cost: Decimal
    direction: str = "long"

    @property
    def return_pct(self) -> Decimal:
        return _pct(self.pnl, self.cost)

    @property
    def hours(self) -> float:
        return (self.closed_at - self.opened_at).total_seconds() / 3600


def round_trips(
    trades: list[Trade], shorts: bool = False
) -> tuple[list[RoundTrip], dict[str, Any] | None]:
    """Group fills into flat→flat round trips (adds and scale-outs allowed).

    With ``shorts``, a sell from flat opens a short (bought back to close);
    otherwise it is a sell with no recorded entry (pre-history) and ignored.
    PnL includes fees on both sides; ``cost`` is the notional committed plus
    entry fees. Returns closed trips and the open one, if any.
    """
    trips: list[RoundTrip] = []
    qty = ZERO  # signed: + long, - short
    basis = ZERO  # entry notional of the open quantity (no fees)
    pnl = ZERO
    invested = ZERO
    opened_at = None
    entries = 0
    for t in trades:
        signed = t.quantity if t.side == Trade.Side.BUY else -t.quantity
        if qty == 0:
            if signed < 0 and not shorts:
                continue  # sell without a recorded entry (pre-history); ignore
            opened_at, pnl, invested, entries, basis = t.executed_at, ZERO, ZERO, 0, ZERO
        if qty == 0 or (qty > 0) == (signed > 0):
            qty += signed
            basis += t.quantity * t.price
            pnl -= t.fee
            invested += t.quantity * t.price + t.fee
            entries += 1
            continue
        closed = min(abs(qty), t.quantity)
        part = basis if closed == abs(qty) else basis * (closed / abs(qty))
        direction = Decimal("1") if qty > 0 else Decimal("-1")
        pnl += (closed * t.price - part) * direction - t.fee
        basis -= part
        qty += closed if qty < 0 else -closed
        if qty == 0:
            trips.append(RoundTrip(opened_at, t.executed_at, entries, pnl, invested,
                                   "long" if direction > 0 else "short"))
            basis = ZERO
    open_trip = None
    if qty != 0 and opened_at is not None:
        open_trip = {"opened_at": opened_at.isoformat(), "entries": entries,
                     "direction": "long" if qty > 0 else "short",
                     "quantity": str(qty), "cost_basis": _q(basis)}
    return trips, open_trip


def trade_stats(trips: list[RoundTrip]) -> dict[str, Any]:
    wins = [t for t in trips if t.pnl > 0]
    losses = [t for t in trips if t.pnl <= 0]
    gross_win = sum((t.pnl for t in wins), ZERO)
    gross_loss = -sum((t.pnl for t in losses), ZERO)
    n = len(trips)
    return {
        "closed_trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": _q(_pct(Decimal(len(wins)), Decimal(n))) if n else None,
        "profit_factor": _q(gross_win / gross_loss) if gross_loss > 0 else None,
        "avg_win": _q(gross_win / len(wins)) if wins else None,
        "avg_loss": _q(-gross_loss / len(losses)) if losses else None,
        "best_trade": _q(max(t.pnl for t in trips)) if trips else None,
        "worst_trade": _q(min(t.pnl for t in trips)) if trips else None,
        "expectancy": _q(sum((t.pnl for t in trips), ZERO) / n) if n else None,
        "avg_return_pct": _q(sum((t.return_pct for t in trips), ZERO) / n) if n else None,
        "avg_holding_hours": round(sum(t.hours for t in trips) / n, 1) if n else None,
    }


_NUMBERS = re.compile(r"-?\d+(\.\d+)?%?")


def rejection_reasons(rows: list[str], top: int = 5) -> list[dict[str, Any]]:
    """Group risk rejections by reason, ignoring the numbers inside messages."""
    counts = Counter(_NUMBERS.sub("#", r).strip() for r in rows)
    return [{"reason": reason, "count": c} for reason, c in counts.most_common(top)]


# ---------------------------------------------------------------------- per bot
def bot_analytics(bot: Bot, range_key: str = "30d", now: datetime | None = None) -> dict[str, Any]:
    now = now or timezone.now()
    since = range_start(range_key, now)
    step = CANDLE_SECONDS.get(bot.interval, 3600)

    snap_qs = EquitySnapshot.objects.filter(bot=bot)
    trade_qs = Trade.objects.filter(bot=bot)
    rej_qs = RiskRejection.objects.filter(bot=bot)
    if since is not None:
        snap_qs = snap_qs.filter(taken_at__gte=since)
        trade_qs = trade_qs.filter(executed_at__gte=since)
        rej_qs = rej_qs.filter(created_at__gte=since)

    snaps = list(snap_qs.order_by("taken_at").values_list("taken_at", "equity", "mark_price"))
    values = [e for _, e, _ in snaps]

    pos = bot.positions.filter(symbol=bot.symbol).first()
    qty = pos.quantity if pos else ZERO
    avg_entry = pos.average_entry if pos else ZERO
    realised_all = pos.realised_pnl if pos else ZERO
    mark = snaps[-1][2] if snaps and snaps[-1][2] is not None else avg_entry
    equity_now = values[-1] if values else bot.allocation + realised_all
    unrealised = (mark - avg_entry) * qty if qty != 0 and avg_entry > 0 else ZERO

    start_equity = values[0] if values else bot.allocation
    period_pnl = equity_now - start_equity
    peak = max(values) if values else equity_now

    # Buy & hold over the same window, from recorded mark prices
    marks = [m for _, _, m in snaps if m]
    benchmark = _q(_pct(marks[-1] - marks[0], marks[0])) if len(marks) >= 2 else None

    # Daily P&L: last equity of each UTC day minus the previous day's last
    last_by_day: dict[str, Decimal] = {}
    for ts, eq, _ in snaps:
        last_by_day[ts.date().isoformat()] = eq
    daily, prev = [], start_equity
    for day, eq in last_by_day.items():
        daily.append({"date": day, "pnl": _q(eq - prev)})
        prev = eq

    # Equity + drawdown curve
    curve, run_peak = [], ZERO
    for ts, eq, _ in snaps:
        run_peak = max(run_peak, eq)
        dd = (run_peak - eq) / run_peak * 100 if run_peak > 0 else ZERO
        curve.append({"t": ts.isoformat(), "equity": _q(eq), "drawdown_pct": _q(dd)})

    trades = list(trade_qs.order_by("executed_at"))
    trips, open_trip = round_trips(trades, shorts=bot.allow_short)
    fees = trade_qs.aggregate(f=Sum("fee"))["f"] or ZERO
    turnover = sum((t.quantity * t.price for t in trades), ZERO)

    deployed = abs(qty) * avg_entry
    return {
        "bot_id": str(bot.id),
        "name": bot.name,
        "symbol": bot.symbol,
        "interval": bot.interval,
        "strategy_key": bot.strategy_key,
        "execution_mode": bot.execution_mode,
        "status": bot.status,
        "range": range_key,
        "simulated": bot.execution_mode != Bot.ExecutionMode.LIVE,
        "disclaimer": (
            "Shadow results use simulated fills on live prices. Not indicative of future performance."
            if bot.execution_mode != Bot.ExecutionMode.LIVE
            else "Past performance is not indicative of future results."
        ),
        "summary": {
            "allocation": _q(bot.allocation),
            "equity": _q(equity_now),
            "period_pnl": _q(period_pnl),
            "period_return_pct": _q(_pct(period_pnl, start_equity)),
            "total_pnl": _q(equity_now - bot.allocation) if bot.allocation else None,
            "total_return_pct": _q(_pct(equity_now - bot.allocation, bot.allocation))
            if bot.allocation
            else None,
            "realised_pnl": _q(realised_all),
            "unrealised_pnl": _q(unrealised),
            "fees_paid": _q(fees),
            "buy_and_hold_return_pct": benchmark,
            "peak_equity": _q(peak),
            "current_drawdown_pct": _q(_pct(peak - equity_now, peak)),
            "max_drawdown_pct": _q(max_drawdown_pct(values)),
            **{k: (str(v) if v is not None else None)
               for k, v in risk_ratios(values, 365 * 86400 / step).items()},
        },
        "position": {
            "quantity": str(qty),
            "direction": "long" if qty > 0 else "short" if qty < 0 else "flat",
            "leverage": str(bot.leverage),
            "funding_pnl": _q(pos.funding_pnl) if pos else "0.00",
            "average_entry": _q(avg_entry, "0.00000001") if qty != 0 else None,
            "mark_price": str(mark) if qty != 0 else None,
            "exposure": _q(abs(qty) * mark) if qty != 0 else "0.00",
            "deployed_pct_of_allocation": _q(_pct(deployed, bot.allocation)) if bot.allocation else "0.00",
            "max_position_pct": str(bot.max_position_pct),
            "stop_loss_pct": str(bot.stop_loss_pct) if bot.stop_loss_pct is not None else None,
            "take_profit_pct": str(bot.take_profit_pct) if bot.take_profit_pct is not None else None,
            "max_drawdown_limit_pct": str(bot.max_drawdown_pct),
            "open_trade": open_trip,
        },
        "trades": {
            **trade_stats(trips),
            "fills": len(trades),
            "buys": sum(1 for t in trades if t.side == Trade.Side.BUY),
            "sells": sum(1 for t in trades if t.side == Trade.Side.SELL),
            "turnover": _q(turnover),
            "recent_round_trips": [
                {"opened_at": t.opened_at.isoformat(), "closed_at": t.closed_at.isoformat(),
                 "entries": t.entries, "pnl": _q(t.pnl), "return_pct": _q(t.return_pct),
                 "direction": t.direction}
                for t in reversed(trips[-10:])
            ],
        },
        "activity": {
            "ticks": len(snaps),
            "last_tick_at": bot.last_tick_at.isoformat() if bot.last_tick_at else None,
            "first_snapshot_at": snaps[0][0].isoformat() if snaps else None,
            "risk_rejections": rej_qs.count(),
            "top_rejection_reasons": rejection_reasons(list(rej_qs.values_list("reason", flat=True)[:2000])),
            "last_error": bot.last_error or None,
        },
        "equity_curve": downsample(curve),
        "daily_pnl": daily[-90:],
    }


# ---------------------------------------------------------------------- compare
def compare_bots(user, range_key: str = "30d", now: datetime | None = None) -> dict[str, Any]:
    """One row per bot for a side-by-side view, plus tier usage."""
    now = now or timezone.now()
    since = range_start(range_key, now)
    bots = list(Bot.objects.filter(owner=user).order_by("-created_at"))

    snaps_by_bot: dict[Any, list[tuple[datetime, Decimal]]] = defaultdict(list)
    qs = EquitySnapshot.objects.filter(bot__in=bots)
    if since is not None:
        qs = qs.filter(taken_at__gte=since)
    for bot_id, ts, eq in qs.order_by("taken_at").values_list("bot_id", "taken_at", "equity"):
        snaps_by_bot[bot_id].append((ts, eq))

    trades_by_bot: dict[Any, list[Trade]] = defaultdict(list)
    tqs = Trade.objects.filter(bot__in=bots)
    if since is not None:
        tqs = tqs.filter(executed_at__gte=since)
    for t in tqs.order_by("executed_at"):
        trades_by_bot[t.bot_id].append(t)

    rows = []
    for bot in bots:
        series = snaps_by_bot.get(bot.id, [])
        values = [e for _, e in series]
        start = values[0] if values else bot.allocation
        end = values[-1] if values else bot.allocation
        trips, _ = round_trips(trades_by_bot.get(bot.id, []), shorts=bot.allow_short)
        stats = trade_stats(trips)
        ratios = risk_ratios(values, 365 * 86400 / CANDLE_SECONDS.get(bot.interval, 3600))
        rows.append({
            "bot_id": str(bot.id),
            "name": bot.name,
            "symbol": bot.symbol,
            "strategy_key": bot.strategy_key,
            "execution_mode": bot.execution_mode,
            "status": bot.status,
            "allocation": _q(bot.allocation),
            "equity": _q(end),
            "return_pct": _q(_pct(end - start, start)),
            "pnl": _q(end - start),
            "max_drawdown_pct": _q(max_drawdown_pct(values)),
            "sharpe": str(ratios["sharpe"]) if ratios["sharpe"] is not None else None,
            "closed_trades": stats["closed_trades"],
            "win_rate_pct": stats["win_rate_pct"],
            # Tiny curve for list sparklines
            "sparkline": [_q(v) for v in downsample(values, 30)],
        })

    from billing.enforcement import user_tier

    tier = user_tier(user)
    active_shadow = sum(
        1 for b in bots
        if b.status != Bot.Status.STOPPED and b.execution_mode != Bot.ExecutionMode.LIVE
    )
    active_live = sum(
        1 for b in bots
        if b.status != Bot.Status.STOPPED and b.execution_mode == Bot.ExecutionMode.LIVE
    )
    return {
        "range": range_key,
        "bots": rows,
        "limits": {
            "tier": tier.display_name,
            "shadow_bots": {"used": active_shadow, "limit": tier.shadow_bots},
            "live_bots": {"used": active_live, "limit": tier.live_bots},
        },
    }
