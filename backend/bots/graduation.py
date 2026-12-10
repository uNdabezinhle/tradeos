"""Demo-first bots: every bot trades the demo wallet until it earns live.

New bots always start in demo (shadow mode: live prices, simulated fills,
simulated wallet). A bot becomes *eligible* for the real account only when its
demo record since ``demo_since`` clears every check below. Promotion is still
an explicit user action (POST /bots/{id}/promote/) behind the existing live
gates (MFA, venue credentials, LIVE_TRADING_ENABLED, legal gate).

No track record guarantees future profit; these checks only filter out bots
that have not shown an edge net of fees. Once live, a bot is on probation:
if its drawdown since promotion breaches ``live_max_drawdown_pct`` it is
liquidated, paused and sent back to demo (see ``check_live_probation``).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.conf import settings
from django.utils import timezone

from bots.models import Bot, EquitySnapshot, Trade

ZERO = Decimal("0")

DEFAULT_CRITERIA: dict[str, Any] = {
    "min_demo_days": 14,
    "min_closed_trades": 20,
    "min_net_return_pct": 0,  # strictly greater than, after fees
    "min_profit_factor": 1.2,
    "max_drawdown_pct": 10,
    "beat_buy_and_hold": True,
    "live_max_drawdown_pct": 5,  # probation: demote past this
    "live_max_drawdown_pct_leveraged": 3,  # tighter for shorts / leverage
}


def probation_limit(bot: Bot) -> Decimal:
    c = criteria()
    two_way = bot.allow_short or (bot.leverage or Decimal("1")) > 1
    key = "live_max_drawdown_pct_leveraged" if two_way else "live_max_drawdown_pct"
    return Decimal(str(c[key]))


def criteria() -> dict[str, Any]:
    return {**DEFAULT_CRITERIA, **getattr(settings, "GRADUATION_CRITERIA", {})}


def demo_window_start(bot: Bot):
    return bot.demo_since or bot.created_at


def _closed_trip_pnls(trades: list[Trade], shorts: bool = False) -> list[Decimal]:
    """PnL (fees included) of each flat→flat round trip, long or short."""
    from bots.analytics import round_trips

    trips, _ = round_trips(trades, shorts=shorts)
    return [t.pnl for t in trips]


def _max_drawdown_pct(equities: list[Decimal]) -> Decimal:
    peak = ZERO
    worst = ZERO
    for e in equities:
        peak = max(peak, e)
        if peak > 0:
            worst = max(worst, (peak - e) / peak * 100)
    return worst


def demo_metrics(bot: Bot) -> dict[str, Any]:
    since = demo_window_start(bot)
    trades = list(
        Trade.objects.filter(bot=bot, executed_at__gte=since)
        .exclude(execution_mode=Bot.ExecutionMode.LIVE)
        .order_by("executed_at")
    )
    snaps = list(
        EquitySnapshot.objects.filter(bot=bot, taken_at__gte=since).order_by("taken_at")
    )
    pnls = _closed_trip_pnls(trades, shorts=bot.allow_short)
    wins = sum((p for p in pnls if p > 0), ZERO)
    losses = -sum((p for p in pnls if p < 0), ZERO)
    if losses > 0:
        profit_factor = wins / losses
    else:
        profit_factor = None if wins == 0 else Decimal("999")

    equities = [s.equity for s in snaps]
    start_equity = equities[0] if equities else (bot.allocation or ZERO)
    end_equity = equities[-1] if equities else start_equity
    net_return = (end_equity - start_equity) / start_equity * 100 if start_equity > 0 else ZERO

    marks = [s.mark_price for s in snaps if s.mark_price]
    buy_hold = (marks[-1] - marks[0]) / marks[0] * 100 if len(marks) >= 2 else None

    days = (timezone.now() - since).total_seconds() / 86400
    return {
        "since": since.isoformat(),
        "days": round(days, 1),
        "closed_trades": len(pnls),
        "net_return_pct": net_return,
        "profit_factor": profit_factor,
        "max_drawdown_pct": _max_drawdown_pct(equities),
        "buy_and_hold_pct": buy_hold,
        "fees_paid": sum((t.fee for t in trades), ZERO),
    }


def _fmt(v, places=2):
    if v is None:
        return None
    return str(Decimal(v).quantize(Decimal(1).scaleb(-places)))


def evaluate(bot: Bot) -> dict[str, Any]:
    """Checklist for promoting ``bot`` from demo to the real account."""
    c = criteria()
    m = demo_metrics(bot)
    checks = [
        {
            "key": "demo_days",
            "label": f"At least {c['min_demo_days']} days in demo",
            "actual": f"{m['days']} days",
            "passed": m["days"] >= c["min_demo_days"],
        },
        {
            "key": "closed_trades",
            "label": f"At least {c['min_closed_trades']} completed trades",
            "actual": str(m["closed_trades"]),
            "passed": m["closed_trades"] >= c["min_closed_trades"],
        },
        {
            "key": "net_return",
            "label": f"Net return above {c['min_net_return_pct']}% after fees",
            "actual": f"{_fmt(m['net_return_pct'])}%",
            "passed": m["net_return_pct"] > Decimal(str(c["min_net_return_pct"])),
        },
        {
            "key": "profit_factor",
            "label": f"Profit factor at least {c['min_profit_factor']}",
            "actual": _fmt(m["profit_factor"]) or "n/a",
            "passed": m["profit_factor"] is not None
            and m["profit_factor"] >= Decimal(str(c["min_profit_factor"])),
        },
        {
            "key": "max_drawdown",
            "label": f"Worst drawdown no more than {c['max_drawdown_pct']}%",
            "actual": f"{_fmt(m['max_drawdown_pct'])}%",
            "passed": m["max_drawdown_pct"] <= Decimal(str(c["max_drawdown_pct"])),
        },
    ]
    if c["beat_buy_and_hold"]:
        bh = m["buy_and_hold_pct"]
        checks.append(
            {
                "key": "beat_buy_and_hold",
                "label": "Beat simply holding the asset",
                "actual": "n/a" if bh is None else f"{_fmt(m['net_return_pct'])}% vs {_fmt(bh)}%",
                "passed": bh is not None and m["net_return_pct"] > bh,
            }
        )
    leverage = bot.leverage or Decimal("1")
    if bot.allow_short or leverage > 1:
        guard_hits = Trade.objects.filter(
            bot=bot, executed_at__gte=demo_window_start(bot),
            signal_reason__startswith="Liquidation guard",
        ).count()
        checks.append(
            {
                "key": "liquidation_guard",
                "label": "Never came close to liquidation in demo",
                "actual": "never" if guard_hits == 0 else f"{guard_hits} time(s)",
                "passed": guard_hits == 0,
            }
        )
    passed = sum(1 for ch in checks if ch["passed"])
    return {
        "bot_id": str(bot.id),
        "execution_mode": bot.execution_mode,
        "eligible": bot.execution_mode != Bot.ExecutionMode.LIVE and passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "checks": checks,
        "metrics": {
            k: (_fmt(v) if isinstance(v, Decimal) else v) for k, v in m.items()
        },
        "graduated_at": bot.graduated_at.isoformat() if bot.graduated_at else None,
        "demoted_at": bot.demoted_at.isoformat() if bot.demoted_at else None,
        "demotion_reason": bot.demotion_reason or None,
        "live_max_drawdown_pct": str(probation_limit(bot)),
        "disclaimer": (
            "Past demo results do not guarantee future profit. Passing these checks "
            "only means the bot has shown an edge after fees in demo."
        ),
    }


def live_drawdown_pct(bot: Bot) -> Decimal:
    if not bot.graduated_at:
        return ZERO
    equities = list(
        EquitySnapshot.objects.filter(bot=bot, taken_at__gte=bot.graduated_at)
        .order_by("taken_at")
        .values_list("equity", flat=True)
    )
    if not equities:
        return ZERO
    peak = max(equities)
    return (peak - equities[-1]) / peak * 100 if peak > 0 else ZERO


def demote_to_demo(bot: Bot, reason: str) -> None:
    now = timezone.now()
    bot.execution_mode = Bot.ExecutionMode.SHADOW
    bot.status = Bot.Status.PAUSED
    bot.demo_since = now
    bot.demoted_at = now
    bot.demotion_reason = reason[:255]
    bot.save(
        update_fields=[
            "execution_mode", "status", "demo_since", "demoted_at",
            "demotion_reason", "updated_at",
        ]
    )


def check_live_probation(bot_id) -> dict[str, Any] | None:
    """Liquidate and demote a live bot whose post-promotion drawdown is too deep."""
    try:
        bot = Bot.objects.get(id=bot_id)
    except Bot.DoesNotExist:
        return None
    if bot.execution_mode != Bot.ExecutionMode.LIVE or not bot.graduated_at:
        return None
    limit = probation_limit(bot)
    dd = live_drawdown_pct(bot)
    if dd <= limit:
        return None
    from bots.engine import liquidate_bot_sync

    liq = liquidate_bot_sync(bot.id)
    bot.refresh_from_db()
    if not liq.get("ok"):
        # Leave it stopped in live mode so nobody mistakes an open position for demo.
        bot.status = Bot.Status.ERROR
        bot.last_error = f"Probation breach ({dd:.2f}%) but liquidation failed: {liq.get('error')}"
        bot.save(update_fields=["status", "last_error", "updated_at"])
        return {"demoted": False, "drawdown_pct": str(dd), "error": liq.get("error")}
    demote_to_demo(
        bot,
        f"Live drawdown {dd:.2f}% exceeded the {limit}% probation limit; position closed.",
    )
    return {"demoted": True, "drawdown_pct": str(dd)}


def promote(bot: Bot) -> None:
    now = timezone.now()
    if bot.source_listing_id:
        # Commission is owed on live profits only: start the mark at today's
        # realised PnL so demo gains are never charged.
        pos = bot.positions.filter(symbol=bot.symbol).first()
        bot.commission_hwm = pos.realised_pnl if pos else Decimal("0")
        bot.save(update_fields=["commission_hwm"])
    bot.execution_mode = Bot.ExecutionMode.LIVE
    bot.status = Bot.Status.PAUSED  # user starts it deliberately
    bot.graduated_at = now
    bot.peak_equity = ZERO
    bot.save(
        update_fields=["execution_mode", "status", "graduated_at", "peak_equity", "updated_at"]
    )
