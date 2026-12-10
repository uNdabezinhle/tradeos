"""Marketplace rules: publishing, copying and commission accrual."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from bots.models import Bot, EquitySnapshot, Position, Trade
from marketplace.models import CommissionCharge, Listing

ZERO = Decimal("0")
CENT = Decimal("0.01")


class MarketplaceError(Exception):
    def __init__(self, message: str, code: str = "marketplace_error"):
        super().__init__(message)
        self.code = code


def max_commission() -> Decimal:
    return Decimal(str(getattr(settings, "MARKETPLACE_MAX_COMMISSION_PCT", "50")))


def platform_share() -> Decimal:
    return Decimal(str(getattr(settings, "MARKETPLACE_PLATFORM_SHARE_PCT", "20")))


def validate_commission(pct) -> Decimal:
    try:
        value = Decimal(str(pct))
    except Exception as exc:
        raise MarketplaceError("Commission must be a number.", "bad_commission") from exc
    cap = max_commission()
    if value < 0 or value > cap:
        raise MarketplaceError(f"Commission must be between 0% and {cap}% of profits.",
                               "bad_commission")
    return value.quantize(CENT)


# ------------------------------------------------------------------ track record
def track_record(bot: Bot) -> dict[str, Any]:
    """Verified stats from the bot's own history; buyers never see self-reported numbers."""
    from bots.analytics import max_drawdown_pct, round_trips, trade_stats

    trades = list(Trade.objects.filter(bot=bot).order_by("executed_at"))
    trips, _ = round_trips(trades, shorts=bot.allow_short)
    stats = trade_stats(trips) if trips else {}
    equities = list(
        EquitySnapshot.objects.filter(bot=bot).order_by("taken_at").values_list("equity", flat=True)
    )
    start = equities[0] if equities else (bot.allocation or ZERO)
    end = equities[-1] if equities else start
    ret = (end - start) / start * 100 if start > 0 else ZERO
    first = trades[0].executed_at if trades else bot.created_at
    days = (timezone.now() - first).total_seconds() / 86400
    live_trades = sum(1 for t in trades if t.execution_mode == Bot.ExecutionMode.LIVE)
    return {
        "days": round(days, 1),
        "closed_trades": len(trips),
        "win_rate_pct": stats.get("win_rate_pct"),
        "profit_factor": stats.get("profit_factor"),
        "total_return_pct": str(ret.quantize(CENT)),
        "max_drawdown_pct": str(max_drawdown_pct(equities).quantize(CENT)),
        "record_type": "live" if live_trades else "demo",
        "live_trades": live_trades,
    }


# ------------------------------------------------------------------ publishing
def publish(user, bot: Bot, *, title: str, description: str, commission_pct,
            reveal_params: bool) -> Listing:
    if bot.owner_id != user.id:
        raise MarketplaceError("You can only list your own bots.", "not_owner")
    if hasattr(bot, "pool"):
        raise MarketplaceError("Pool bots can't be listed.", "pool_bot")
    if hasattr(bot, "listing"):
        raise MarketplaceError("This bot is already listed; edit the listing instead.",
                               "already_listed")
    if bot.source_listing_id and not bot.source_listing.reveal_params:
        raise MarketplaceError("This bot is a copy of another creator's private strategy "
                               "and can't be relisted.", "not_yours_to_list")
    rec = track_record(bot)
    min_days = getattr(settings, "MARKETPLACE_MIN_DAYS", 7)
    min_trades = getattr(settings, "MARKETPLACE_MIN_TRADES", 10)
    if rec["days"] < min_days or rec["closed_trades"] < min_trades:
        raise MarketplaceError(
            f"A bot needs at least {min_days} days and {min_trades} completed trades of "
            f"history before it can be listed (it has {rec['days']} days and "
            f"{rec['closed_trades']} trades).",
            "not_enough_history",
        )
    title = (title or "").strip()
    if len(title) < 3:
        raise MarketplaceError("Give the listing a title (3–80 characters).", "bad_title")
    return Listing.objects.create(
        owner=user, bot=bot, title=title[:80], description=(description or "")[:2000],
        commission_pct=validate_commission(commission_pct), reveal_params=bool(reveal_params),
    )


# ------------------------------------------------------------------ copying
COPIED_FIELDS = (
    "venue", "symbol", "interval", "strategy_key", "strategy_params", "max_position_pct",
    "stop_loss_pct", "take_profit_pct", "max_daily_loss_pct", "max_drawdown_pct",
    "allow_short", "leverage", "max_hold_minutes",
)


def copy_listing(user, listing: Listing, *, name: str | None = None,
                 allocation: Decimal | None = None) -> Bot:
    """Create the subscriber's own bot from the listing. Always starts on the
    demo wallet; the commission rate is fixed at today's value."""
    from billing.enforcement import TierLimitError, assert_can_create_bot
    from wallet.services import allocate_to_bot

    if listing.status != Listing.Status.PUBLISHED:
        raise MarketplaceError("This listing isn't available any more.", "unavailable")
    if listing.owner_id == user.id:
        raise MarketplaceError("That's your own listing.", "own_listing")
    src = listing.bot
    try:
        assert_can_create_bot(user, execution_mode=Bot.ExecutionMode.SHADOW, venue=src.venue)
    except TierLimitError as exc:
        raise MarketplaceError(str(exc), "tier_limit") from exc
    with transaction.atomic():
        bot = Bot.objects.create(
            owner=user,
            name=(name or listing.title)[:128],
            **{f: getattr(src, f) for f in COPIED_FIELDS},
            execution_mode=Bot.ExecutionMode.SHADOW,
            status=Bot.Status.PAUSED,
            demo_since=timezone.now(),
            source_listing=listing,
            commission_pct=listing.commission_pct,
            allocation=ZERO,
        )
        if allocation and allocation > 0:
            allocate_to_bot(user, bot, Decimal(str(allocation)))
            bot.refresh_from_db()
    return bot


# ------------------------------------------------------------------ commissions
def accrue_commission(bot: Bot, pos: Position) -> CommissionCharge | None:
    """Charge commission on realised profit above the copy's high-water mark.

    Called after every fill. Only LIVE copies accrue (demo profits aren't
    money). Losses lower nothing: the mark only rises, so a copier never pays
    twice for the same profit and pays nothing until losses are recovered.
    """
    if not bot.source_listing_id or not bot.commission_pct:
        return None
    if bot.execution_mode != Bot.ExecutionMode.LIVE:
        return None
    with transaction.atomic():
        locked = Bot.objects.select_for_update().get(pk=bot.pk)
        realised = Position.objects.get(pk=pos.pk).realised_pnl
        gain = realised - locked.commission_hwm
        if gain <= 0:
            return None
        locked.commission_hwm = realised
        locked.save(update_fields=["commission_hwm", "updated_at"])
        commission = (gain * locked.commission_pct / 100).quantize(Decimal("0.00000001"))
        fee = (commission * platform_share() / 100).quantize(Decimal("0.00000001"))
        listing = locked.source_listing
        return CommissionCharge.objects.create(
            listing=listing, creator_id=listing.owner_id, subscriber_id=locked.owner_id,
            bot=locked, profit_base=gain, rate_pct=locked.commission_pct,
            commission=commission, platform_fee=fee, creator_amount=commission - fee,
        )


def demo_commission_preview(bot: Bot) -> Decimal:
    """What a demo copy would owe if its profits were real (for the subscriber)."""
    if not bot.source_listing_id or not bot.commission_pct:
        return ZERO
    pos = bot.positions.filter(symbol=bot.symbol).first()
    realised = pos.realised_pnl if pos else ZERO
    return max(ZERO, realised - bot.commission_hwm) * bot.commission_pct / 100


# ------------------------------------------------------------------ privacy
_REDACTIONS = [
    (r"\b(SMA|EMA|RSI)\s*\(\s*[\d.]+\s*\)", r"\1"),  # SMA(10) → SMA
    (r"\b(SMA|EMA)\d+\b", r"\1"),  # EMA9 → EMA
    (r"\b\d+-(bar|candle|period)\b", r"N-\1"),  # 20-bar → N-bar
    (r"\b(oversold|overbought|band|bands|σ)\s*[\d.]+", r"\1"),
    (r"\(\s*[\d.]+\s*σ\s*\)", ""),
    (r"\b(period|limit)\s*[\d.]+", r"\1"),
]


def strategy_hidden(bot: Bot) -> bool:
    listing = bot.source_listing if bot.source_listing_id else None
    return bool(listing and not listing.reveal_params and listing.owner_id != bot.owner_id)


def redact_reason(reason: str) -> str:
    """Strip indicator settings from a signal reason for private strategies
    ("Fast SMA(10) crossed above slow SMA(30)" → "Fast SMA crossed above slow SMA").
    Prices, P&L and stop/target percentages stay visible."""
    import re

    out = reason or ""
    for pattern, repl in _REDACTIONS:
        out = re.sub(pattern, repl, out)
    return re.sub(r"\s{2,}", " ", out).strip()
