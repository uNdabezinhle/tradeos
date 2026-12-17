"""Celery tasks — per-bot ticks with Redis locks and interval-aware beat."""

from __future__ import annotations

import logging

from celery import shared_task
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger("bots.tasks")

LOCK_TTL = 300

# Map bot interval strings to minimum seconds between ticks
INTERVAL_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}


@shared_task(bind=True, max_retries=3, default_retry_delay=5)
def tick_bot(self, bot_id: str):
    lock_key = f"tick-lock:{bot_id}"
    acquired = cache.add(lock_key, self.request.id or "1", timeout=LOCK_TTL)
    if not acquired:
        logger.info("Skipping overlapping tick for bot %s", bot_id)
        return {"ok": False, "error": "lock_not_acquired"}
    try:
        from bots.engine import run_tick_sync

        return run_tick_sync(bot_id)
    finally:
        cache.delete(lock_key)


@shared_task
def dispatch_ticks():
    """
    Beat fan-out every 60s: only enqueue bots whose interval is due.

    A bot on 1h is ticked at most once per hour (based on last_tick_at).
    """
    from bots.models import Bot

    if cache.get("global_beat_paused"):
        logger.warning("Beat paused via kill switch / pause_beat")
        return {"dispatched": 0, "paused": True}

    now = timezone.now()
    running = Bot.objects.filter(status=Bot.Status.RUNNING).only(
        "id", "interval", "last_tick_at"
    )
    dispatched = 0
    skipped = 0
    for bot in running:
        period = INTERVAL_SECONDS.get(bot.interval, 3600)
        if bot.last_tick_at is not None:
            elapsed = (now - bot.last_tick_at).total_seconds()
            if elapsed < period - 5:  # small slack for beat jitter
                skipped += 1
                continue
        tick_bot.delay(str(bot.id))
        dispatched += 1
    return {"dispatched": dispatched, "skipped_not_due": skipped}


@shared_task(bind=True)
def risk_check_bot(self, bot_id: str):
    """Fast exit check for one bot; shares the tick lock so it never overlaps a tick."""
    lock_key = f"tick-lock:{bot_id}"
    if not cache.add(lock_key, self.request.id or "1", timeout=LOCK_TTL):
        return {"ok": False, "error": "lock_not_acquired"}
    try:
        from bots.engine import run_risk_check_sync

        return run_risk_check_sync(bot_id)
    finally:
        cache.delete(lock_key)


@shared_task
def fast_risk_checks():
    """Every ~10s: scalping bots, and bots using trailing / break-even stops or a
    take-profit ladder, get their exits checked on the live price instead of
    waiting for the next candle."""
    from django.db.models import Q

    from bots.engine import FAST_RISK_INTERVALS
    from bots.models import Bot

    if cache.get("global_beat_paused"):
        return {"dispatched": 0, "paused": True}
    bots = (
        Bot.objects.filter(status=Bot.Status.RUNNING)
        .filter(Q(interval__in=FAST_RISK_INTERVALS) | Q(max_hold_minutes__isnull=False)
                | Q(trailing_stop_pct__isnull=False) | Q(breakeven_trigger_pct__isnull=False)
                | ~Q(take_profit_ladder=[]))
        .filter(positions__quantity__isnull=False)
        .exclude(positions__quantity=0)
        .values_list("id", flat=True)
        .distinct()
    )
    n = 0
    for bot_id in bots:
        risk_check_bot.delay(str(bot_id))
        n += 1
    return {"dispatched": n}


def _two_way_kwargs(payload: dict) -> dict:
    """allow_short / leverage / funding for backtests (futures default funding)."""
    from decimal import Decimal

    lev = Decimal(str(payload.get("leverage", "1") or "1"))
    default_funding = "0.0001" if payload.get("venue") == "binance_futures" else "0"
    hold = payload.get("max_hold_minutes")
    return {
        "max_hold_seconds": int(hold) * 60 if hold else None,
        "allow_short": bool(payload.get("allow_short", False)),
        "leverage": max(Decimal("1"), min(lev, Decimal("5"))),
        "funding_rate_8h": Decimal(str(payload.get("funding_rate_8h", default_funding))),
    }


def _exit_kwargs(payload: dict) -> dict:
    """Trailing / break-even stops and take-profit ladder for backtests."""
    from decimal import Decimal

    def dec(name):
        v = payload.get(name)
        return Decimal(str(v)) if v not in (None, "") else None

    return {"trailing_stop_pct": dec("trailing_stop_pct"),
            "breakeven_trigger_pct": dec("breakeven_trigger_pct"),
            "take_profit_ladder": payload.get("take_profit_ladder") or None}


def _load_candles(payload: dict):
    """Synthetic or venue candles for a backtest payload (venue falls back to synthetic)."""
    from bots.backtest import generate_synthetic_candles
    from brokers.markets import synthetic_seed, synthetic_start_price

    symbol = payload.get("symbol", "BTC/USDT")

    def synthetic():
        return generate_synthetic_candles(
            n=int(payload.get("bars", 500)),
            start_price=synthetic_start_price(symbol),
            seed=synthetic_seed(symbol),
            step_seconds=INTERVAL_SECONDS.get(payload.get("interval", "1h"), 3600),
        )

    if payload.get("use_synthetic", True):
        return synthetic()

    import asyncio

    from bots.venues import data_adapter

    try:
        adapter = data_adapter(payload.get("venue", "binance"), payload.get("owner_id"))
    except Exception as exc:  # e.g. MetaTrader not connected
        logger.warning("Venue unavailable (%s); falling back to synthetic", exc)
        return synthetic()

    async def _fetch():
        try:
            return await adapter.get_candles(
                symbol,
                payload.get("interval", "1h"),
                limit=int(payload.get("bars", 500)),
            )
        finally:
            aclose = getattr(adapter, "aclose", None)
            if callable(aclose):
                await aclose()

    try:
        return asyncio.run(_fetch())
    except Exception as exc:
        logger.warning("Venue candles failed (%s); falling back to synthetic", exc)
        return synthetic()


@shared_task
def run_backtest_task(payload: dict) -> dict:
    """Execute backtest; always returns SIMULATED mode + disclaimer."""
    from decimal import Decimal

    from bots.backtest import run_backtest

    candles = _load_candles(payload)

    stop = payload.get("stop_loss_pct")
    take = payload.get("take_profit_pct")
    result = run_backtest(
        strategy_key=payload["strategy_key"],
        strategy_params=payload.get("strategy_params") or {},
        symbol=payload.get("symbol", "BTC/USDT"),
        candles=candles,
        allocation=Decimal(str(payload.get("allocation", "10000"))),
        max_position_pct=Decimal(str(payload.get("max_position_pct", "25"))),
        stop_loss_pct=Decimal(str(stop)) if stop is not None else Decimal("5"),
        take_profit_pct=Decimal(str(take)) if take is not None else None,
        **_two_way_kwargs(payload),
        **_exit_kwargs(payload),
    )
    return {
        "status": "complete",
        "mode": result.mode,
        "disclaimer": result.disclaimer,
        "metrics": result.metrics,
        "equity_curve": result.equity_curve,
        "trades": result.trades,
    }


@shared_task
def run_walk_forward_task(payload: dict) -> dict:
    """Walk-forward validation; SIMULATED mode + disclaimer."""
    from decimal import Decimal

    from bots.walkforward import run_walk_forward

    stop = payload.get("stop_loss_pct")
    take = payload.get("take_profit_pct")
    result = run_walk_forward(
        strategy_key=payload["strategy_key"],
        base_params=payload.get("strategy_params") or {},
        grid=payload.get("grid") or None,
        candles=_load_candles(payload),
        symbol=payload.get("symbol", "BTC/USDT"),
        allocation=Decimal(str(payload.get("allocation", "10000"))),
        folds=int(payload.get("folds", 4)),
        in_sample_pct=Decimal(str(payload.get("in_sample_pct", "70"))),
        anchored=bool(payload.get("anchored", False)),
        objective=payload.get("objective", "total_return"),
        max_position_pct=Decimal(str(payload.get("max_position_pct", "25"))),
        stop_loss_pct=Decimal(str(stop)) if stop is not None else Decimal("5"),
        take_profit_pct=Decimal(str(take)) if take is not None else None,
        **_two_way_kwargs(payload),
    )
    return {"status": "complete", **result}


@shared_task
def reconcile_all_live():
    """Periodic reconciliation for all running LIVE bots."""
    from bots.models import Bot
    from bots.reconciliation import reconcile_bot
    from ops.alerts import emit_alert

    reports = []
    for bot in Bot.objects.filter(
        status=Bot.Status.RUNNING, execution_mode=Bot.ExecutionMode.LIVE
    ):
        report = reconcile_bot(bot)
        reports.append(report)
        if report.get("diverged"):
            emit_alert(
                "reconciliation_divergence",
                severity="sev2",
                message=f"Bot {bot.id} position divergence",
                detail=report,
            )
    return {"checked": len(reports), "reports": reports}


@shared_task
def check_ledger_balance():
    """Sev-1 if any recent ledger transaction has unbalanced legs."""
    from decimal import Decimal

    from django.db.models import Sum

    from ops.alerts import emit_alert
    from wallet.models import LedgerTransaction

    bad = []
    for tx in LedgerTransaction.objects.order_by("-created_at")[:200]:
        total = tx.entries.aggregate(s=Sum("amount"))["s"] or Decimal("0")
        if total != Decimal("0"):
            bad.append(str(tx.reference))
    if bad:
        emit_alert(
            "ledger_imbalance",
            severity="sev1",
            message=f"Ledger imbalance on {len(bad)} transaction(s)",
            detail={"references": bad[:20]},
        )
    return {"imbalanced": bad}


@shared_task
def run_optimize_task(payload: dict) -> dict:
    """Parameter search + overfitting checks; SIMULATED mode + disclaimer."""
    from decimal import Decimal

    from bots.optimizer import optimize

    stop = payload.get("stop_loss_pct")
    take = payload.get("take_profit_pct")
    dd = payload.get("max_drawdown_pct")
    kw = {**_two_way_kwargs(payload), **_exit_kwargs(payload)}
    result = optimize(
        strategy_key=payload["strategy_key"],
        base_params=payload.get("strategy_params") or {},
        candles=_load_candles(payload),
        symbol=payload.get("symbol", "BTC/USDT"),
        allocation=Decimal(str(payload.get("allocation", "10000"))),
        search=payload.get("search") or None,
        include_risk=bool(payload.get("include_risk", False)),
        objective=payload.get("objective", "total_return"),
        trials=int(payload.get("trials", 60)),
        min_trades=int(payload.get("min_trades", 10)),
        max_drawdown_pct=Decimal(str(dd)) if dd not in (None, "") else None,
        max_position_pct=Decimal(str(payload.get("max_position_pct", "25"))),
        stop_loss_pct=Decimal(str(stop)) if stop is not None else Decimal("5"),
        take_profit_pct=Decimal(str(take)) if take is not None else None,
        folds=int(payload.get("folds", 4)),
        extra=kw,
    )
    return {"status": "complete", **result}


@shared_task(bind=True)
def execute_webhook_signal(self, signal_id: str) -> dict:
    """Run one TradingView alert, serialised with the bot's ticks."""
    import time

    from bots.engine import run_signal_sync
    from bots.models import WebhookSignal

    sig = WebhookSignal.objects.filter(pk=signal_id).only("bot_id").first()
    if sig is None:
        return {"ok": False, "error": "signal_not_found"}
    lock_key = f"tick-lock:{sig.bot_id}"
    for _ in range(20):  # wait up to ~10 s for a running tick to finish
        if cache.add(lock_key, self.request.id or "1", timeout=LOCK_TTL):
            break
        time.sleep(0.5)
    else:
        return {"ok": False, "error": "lock_not_acquired"}
    try:
        return run_signal_sync(signal_id)
    finally:
        cache.delete(lock_key)


@shared_task
def sync_markets_task(venue: str | None = None):
    """Refresh full market lists from the public venues (or one venue)."""
    from brokers.market_sync import SyncError, sync_all_public, sync_public

    if venue:
        try:
            return {venue: sync_public(venue)}
        except SyncError as exc:
            return {venue: str(exc)}
    return sync_all_public()

