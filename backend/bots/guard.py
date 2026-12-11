"""Account risk guard: limits across all of a user's bots.

* Daily loss: today's change in equity across in-scope bots (since local
  midnight), as % of the start-of-day equity and/or in dollars. A trip blocks
  new entries until the next local midnight; with on_trip=flatten it also
  closes every position and stops the bots.
* Max exposure: total open notional across in-scope bots; an entry that would
  go over it is refused.
* Max running bots: refused at start.
* Kill switch: stops every bot (optionally flattening) and blocks entries and
  starts until the user releases it.

Exits are never blocked: stop-losses and take-profits keep working.
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any

from django.core.cache import cache
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from bots.models import AccountRiskGuard, Bot, EquitySnapshot, Position

logger = logging.getLogger("bots")
ZERO = Decimal("0")
PREFIX = "Account risk guard"


def guard_for(user) -> AccountRiskGuard:
    guard, _ = AccountRiskGuard.objects.get_or_create(user=user)
    return guard


def _existing(user_id) -> AccountRiskGuard | None:
    return AccountRiskGuard.objects.filter(user_id=user_id).first()


def day_start(now: datetime | None = None) -> datetime:
    local = timezone.localtime(now or timezone.now())
    return timezone.make_aware(datetime.combine(local.date(), time.min),
                               timezone.get_current_timezone())


def next_midnight(now: datetime | None = None) -> datetime:
    return day_start(now) + timedelta(days=1)


def in_scope(guard: AccountRiskGuard, bot: Bot) -> bool:
    return guard.scope == AccountRiskGuard.Scope.ALL or \
        bot.execution_mode == Bot.ExecutionMode.LIVE


def _scope_bots(guard: AccountRiskGuard):
    qs = Bot.objects.filter(owner_id=guard.user_id)
    if guard.scope == AccountRiskGuard.Scope.LIVE:
        qs = qs.filter(execution_mode=Bot.ExecutionMode.LIVE)
    return qs


def is_locked(guard: AccountRiskGuard, now: datetime | None = None) -> bool:
    if guard.kill_switch:
        return True
    return bool(guard.locked_until and guard.locked_until > (now or timezone.now()))


# ------------------------------------------------------------------ measures
def daily_pnl(guard: AccountRiskGuard) -> dict[str, Decimal]:
    """Start-of-day vs latest equity summed over in-scope bots."""
    start = day_start()
    start_total = current_total = ZERO
    for bot in _scope_bots(guard).only("id", "allocation", "created_at"):
        latest = EquitySnapshot.objects.filter(bot=bot).order_by("-taken_at") \
            .values_list("equity", flat=True).first()
        if latest is None:
            continue
        before = EquitySnapshot.objects.filter(bot=bot, taken_at__lt=start) \
            .order_by("-taken_at").values_list("equity", flat=True).first()
        if before is None:
            before = EquitySnapshot.objects.filter(bot=bot, taken_at__gte=start) \
                .order_by("taken_at").values_list("equity", flat=True).first()
        start_total += before or ZERO
        current_total += latest
    pnl = current_total - start_total
    pct = (pnl / start_total * 100) if start_total > 0 else ZERO
    return {"start_equity": start_total, "equity": current_total, "pnl": pnl, "pnl_pct": pct}


def exposure(guard: AccountRiskGuard, exclude_bot_id=None) -> Decimal:
    """Open notional (|qty| × last mark) across in-scope bots."""
    last_mark = EquitySnapshot.objects.filter(bot_id=OuterRef("bot_id")) \
        .order_by("-taken_at").values("mark_price")[:1]
    bots = _scope_bots(guard)
    if exclude_bot_id:
        bots = bots.exclude(id=exclude_bot_id)
    total = ZERO
    rows = Position.objects.filter(bot__in=bots).exclude(quantity=0) \
        .annotate(mark=Subquery(last_mark)).values_list("quantity", "average_entry", "mark")
    for qty, entry, mark in rows:
        total += abs(qty) * (mark or entry or ZERO)
    return total


# ------------------------------------------------------------------ gates
def entry_block_reason(bot: Bot, notional: Decimal) -> str | None:
    """Why a new entry for this bot must be refused, or None."""
    from markets.events import entry_block_reason as news_block

    news = news_block(bot)
    if news:
        return news
    guard = _existing(bot.owner_id)
    if guard is None or not guard.enabled:
        return None
    if guard.kill_switch:
        return f"{PREFIX}: kill switch is on; no new entries."
    if not in_scope(guard, bot):
        return None
    if is_locked(guard):
        until = timezone.localtime(guard.locked_until).strftime("%H:%M")
        return f"{PREFIX}: {guard.trip_reason or 'limit hit'}. New entries blocked until {until}."
    if guard.max_exposure_usd is not None:
        current = exposure(guard, exclude_bot_id=bot.id)
        own = Position.objects.filter(bot=bot).exclude(quantity=0).first()
        own_notional = abs(own.quantity) * own.average_entry if own else ZERO
        if current + own_notional + notional > guard.max_exposure_usd:
            return (f"{PREFIX}: entry would take total exposure to "
                    f"{(current + own_notional + notional):.2f}, over the "
                    f"{guard.max_exposure_usd} limit.")
    return None


def start_block_reason(user, bot: Bot) -> str | None:
    guard = _existing(user.id)
    if guard is None or not guard.enabled:
        return None
    if guard.kill_switch:
        return "Your kill switch is on. Release it in Risk guard before starting bots."
    if not in_scope(guard, bot):
        return None
    if is_locked(guard):
        return f"{PREFIX}: {guard.trip_reason}. Bots can start again after midnight."
    if guard.max_running_bots is not None:
        running = _scope_bots(guard).filter(status=Bot.Status.RUNNING).exclude(id=bot.id).count()
        if running >= guard.max_running_bots:
            return f"{PREFIX}: you already run {running} bots (limit {guard.max_running_bots})."
    return None


# ------------------------------------------------------------------ trips
def _breach(guard: AccountRiskGuard) -> str | None:
    if guard.daily_loss_limit_pct is None and guard.daily_loss_limit_usd is None:
        return None
    d = daily_pnl(guard)
    if d["pnl"] >= 0:
        return None
    loss = -d["pnl"]
    if guard.daily_loss_limit_usd is not None and loss >= guard.daily_loss_limit_usd:
        return f"daily loss {loss:.2f} reached the {guard.daily_loss_limit_usd} limit"
    if guard.daily_loss_limit_pct is not None and -d["pnl_pct"] >= guard.daily_loss_limit_pct:
        return f"daily loss {-d['pnl_pct']:.2f}% reached the {guard.daily_loss_limit_pct}% limit"
    return None


def check_after_tick(bot_id, *, force: bool = False) -> dict[str, Any] | None:
    """Called after every tick. Cheap when nothing is configured; otherwise
    evaluated at most every 20 s per user unless the tick filled."""
    bot = Bot.objects.filter(id=bot_id).only("id", "owner_id", "execution_mode").first()
    if bot is None:
        return None
    guard = _existing(bot.owner_id)
    if guard is None or not guard.enabled or guard.kill_switch or is_locked(guard):
        return None
    if not in_scope(guard, bot):
        return None
    key = f"riskguard:checked:{guard.user_id}"
    if not force and cache.get(key):
        return None
    cache.set(key, "1", 20)
    reason = _breach(guard)
    if reason is None:
        return None
    return trip(guard, reason)


def trip(guard: AccountRiskGuard, reason: str) -> dict[str, Any]:
    from notifications.models import Kind
    from notifications.services import notify

    now = timezone.now()
    guard.tripped_at = now
    guard.trip_reason = reason[:255]
    guard.locked_until = next_midnight(now)
    guard.save(update_fields=["tripped_at", "trip_reason", "locked_until", "updated_at"])
    flattened = []
    if guard.on_trip == AccountRiskGuard.OnTrip.FLATTEN:
        flattened = _flatten(_scope_bots(guard), f"{PREFIX}: {reason}; position closed")
    notify(guard.user, Kind.RISK_GUARD, "Account risk limit hit",
           f"{reason[:1].upper()}{reason[1:]}. New entries are blocked until midnight"
           + (f"; {len(flattened)} bot(s) closed out and stopped." if flattened else
              ". Open positions keep their stop-loss and take-profit."),
           dedupe_key=f"riskguard:{guard.user_id}:{timezone.localdate()}")
    return {"tripped": True, "reason": reason, "flattened": flattened,
            "locked_until": guard.locked_until.isoformat()}


def _flatten(bots, reason: str) -> list[str]:
    from bots.engine import liquidate_bot_sync

    done = []
    for b in bots.filter(status__in=[Bot.Status.RUNNING, Bot.Status.PAUSED]):
        out = liquidate_bot_sync(b.id, reason=reason)
        if out.get("ok"):
            done.append(str(b.id))
        else:
            logger.warning("Guard flatten failed for %s: %s", b.id, out.get("error"))
    return done


def engage_kill_switch(user, *, flatten: bool = False, live_only: bool = False) -> dict[str, Any]:
    guard = guard_for(user)
    guard.kill_switch = True
    guard.tripped_at = timezone.now()
    guard.trip_reason = "kill switch"
    guard.save(update_fields=["kill_switch", "tripped_at", "trip_reason", "updated_at"])
    bots = Bot.objects.filter(owner=user)
    if live_only:
        bots = bots.filter(execution_mode=Bot.ExecutionMode.LIVE)
    flattened = _flatten(bots, f"{PREFIX}: kill switch; position closed") if flatten else []
    stopped = bots.filter(status__in=[Bot.Status.RUNNING, Bot.Status.PAUSED]) \
        .update(status=Bot.Status.STOPPED)
    return {"stopped": stopped + len(flattened), "flattened": flattened}


def release(user) -> AccountRiskGuard:
    """Release the kill switch. A daily-limit lock still runs to midnight."""
    guard = guard_for(user)
    guard.kill_switch = False
    if not (guard.locked_until and guard.locked_until > timezone.now()):
        guard.trip_reason = ""
    guard.save(update_fields=["kill_switch", "trip_reason", "updated_at"])
    return guard


def status_payload(guard: AccountRiskGuard) -> dict[str, Any]:
    d = daily_pnl(guard)
    return {
        "enabled": guard.enabled,
        "scope": guard.scope,
        "daily_loss_limit_pct": str(guard.daily_loss_limit_pct)
        if guard.daily_loss_limit_pct is not None else None,
        "daily_loss_limit_usd": str(guard.daily_loss_limit_usd)
        if guard.daily_loss_limit_usd is not None else None,
        "max_exposure_usd": str(guard.max_exposure_usd)
        if guard.max_exposure_usd is not None else None,
        "max_running_bots": guard.max_running_bots,
        "on_trip": guard.on_trip,
        "kill_switch": guard.kill_switch,
        "locked": is_locked(guard),
        "locked_until": guard.locked_until.isoformat()
        if guard.locked_until and guard.locked_until > timezone.now() else None,
        "trip_reason": guard.trip_reason,
        "today": {k: str(v.quantize(Decimal("0.01"))) for k, v in d.items()},
        "exposure": str(exposure(guard).quantize(Decimal("0.01"))),
        "running_bots": _scope_bots(guard).filter(status=Bot.Status.RUNNING).count(),
    }
