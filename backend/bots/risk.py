"""
RiskManager — sits between strategy evaluation and order submission (ADR-003).

A strategy MUST NOT be able to bypass this module. Coverage target ≥ 95%.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any


class Intent(StrEnum):
    HOLD = "hold"
    ENTER_LONG = "enter_long"
    EXIT_LONG = "exit_long"
    ENTER_SHORT = "enter_short"
    EXIT_SHORT = "exit_short"


ENTRY_INTENTS = (Intent.ENTER_LONG, Intent.ENTER_SHORT)
EXIT_INTENTS = (Intent.EXIT_LONG, Intent.EXIT_SHORT)

# Force an exit once a leveraged position has lost this share of the move that
# would liquidate it (100% / leverage), well before the exchange would.
LIQUIDATION_GUARD_SHARE = Decimal("0.8")


@dataclass(frozen=True)
class Signal:
    intent: Intent
    confidence: Decimal = Decimal("1")
    reason: str = ""


@dataclass(frozen=True)
class RiskDecision:
    allowed: bool
    intent: Intent
    reason: str
    size_pct: Decimal = Decimal("0")  # fraction of allocation to deploy (0–1)
    override: bool = False  # True when SL/TP forced the intent
    exit_fraction: Decimal = Decimal("1")  # share of the open position to close
    ladder_step: int | None = None  # take-profit ladder step this exit completes


@dataclass
class RiskContext:
    allocation: Decimal
    cash: Decimal
    position_quantity: Decimal
    average_entry: Decimal
    mark_price: Decimal
    peak_equity: Decimal
    equity: Decimal
    max_position_pct: Decimal  # e.g. 25 means 25%
    stop_loss_pct: Decimal | None
    take_profit_pct: Decimal | None
    max_drawdown_pct: Decimal | None
    leverage: Decimal = Decimal("1")
    held_seconds: int | None = None  # how long the open position has been held
    max_hold_seconds: int | None = None  # scalping: close after this long
    # Smarter exits (bots/exits.py keeps their per-position state).
    trailing_stop_pct: Decimal | None = None
    extreme_price: Decimal | None = None  # best price since entry
    breakeven_armed: bool = False  # profit reached the trigger: stop now at entry
    tp_ladder: tuple = ()  # ((at_pct, sell_pct), ...) sorted by at_pct
    ladder_done: frozenset = frozenset()
    initial_quantity: Decimal | None = None  # size when the position was opened


class RiskManager:
    """Pure risk logic — no I/O. Easy to unit test exhaustively."""

    def forced_exit(self, ctx: RiskContext) -> RiskDecision | None:
        """
        Evaluate protective exits BEFORE the strategy votes (tick ordering).
        Stop-loss, take-profit and the liquidation guard override the strategy
        (FR-042). Works for longs (quantity > 0) and shorts (quantity < 0).
        """
        if ctx.position_quantity == 0 or ctx.average_entry <= 0:
            return None

        short = ctx.position_quantity < 0
        exit_intent = Intent.EXIT_SHORT if short else Intent.EXIT_LONG
        move_pct = (ctx.mark_price - ctx.average_entry) / ctx.average_entry * Decimal("100")
        pnl_pct = -move_pct if short else move_pct  # price move in the position's favour

        leverage = max(ctx.leverage or Decimal("1"), Decimal("1"))
        if leverage > 1:
            guard = LIQUIDATION_GUARD_SHARE * Decimal("100") / leverage
            if pnl_pct <= -guard:
                return RiskDecision(
                    allowed=True,
                    intent=exit_intent,
                    reason=(
                        f"Liquidation guard at {pnl_pct:.4f}% "
                        f"({leverage}x liquidates near {-(Decimal('100') / leverage):.2f}%)"
                    ),
                    size_pct=Decimal("1"),
                    override=True,
                )
        if ctx.stop_loss_pct is not None and pnl_pct <= -abs(ctx.stop_loss_pct):
            return RiskDecision(
                allowed=True,
                intent=exit_intent,
                reason=f"Stop-loss triggered at {pnl_pct:.4f}% (limit {-abs(ctx.stop_loss_pct)}%)",
                size_pct=Decimal("1"),
                override=True,
            )
        if ctx.trailing_stop_pct and ctx.extreme_price and ctx.extreme_price > 0:
            if short:
                retrace = (ctx.mark_price - ctx.extreme_price) / ctx.extreme_price * 100
            else:
                retrace = (ctx.extreme_price - ctx.mark_price) / ctx.extreme_price * 100
            if retrace >= abs(ctx.trailing_stop_pct):
                return RiskDecision(
                    allowed=True, intent=exit_intent, size_pct=Decimal("1"), override=True,
                    reason=(f"Trailing stop: {retrace:.2f}% back from the "
                            f"{'low' if short else 'high'} of {ctx.extreme_price:.8g} "
                            f"(trail {abs(ctx.trailing_stop_pct)}%), P&L {pnl_pct:.2f}%"),
                )
        if ctx.breakeven_armed and pnl_pct <= 0:
            return RiskDecision(
                allowed=True, intent=exit_intent, size_pct=Decimal("1"), override=True,
                reason=f"Break-even stop: price back to entry ({pnl_pct:.2f}%)",
            )
        if ctx.take_profit_pct is not None and pnl_pct >= abs(ctx.take_profit_pct):
            return RiskDecision(
                allowed=True,
                intent=exit_intent,
                reason=f"Take-profit triggered at {pnl_pct:.4f}% (limit {abs(ctx.take_profit_pct)}%)",
                size_pct=Decimal("1"),
                override=True,
            )
        for step, (at_pct, sell_pct) in enumerate(ctx.tp_ladder):
            if step in ctx.ladder_done or pnl_pct < at_pct:
                continue
            initial = ctx.initial_quantity or abs(ctx.position_quantity)
            fraction = min(Decimal("1"), initial * sell_pct / 100 / abs(ctx.position_quantity))
            return RiskDecision(
                allowed=True, intent=exit_intent, size_pct=Decimal("1"), override=True,
                exit_fraction=fraction, ladder_step=step,
                reason=(f"Take-profit step {step + 1}: +{pnl_pct:.2f}% reached {at_pct}%, "
                        f"selling {sell_pct}% of the position"),
            )
        if (
            ctx.max_hold_seconds
            and ctx.held_seconds is not None
            and ctx.held_seconds >= ctx.max_hold_seconds
        ):
            return RiskDecision(
                allowed=True,
                intent=exit_intent,
                reason=(
                    f"Time exit after {ctx.held_seconds // 60} min "
                    f"(max hold {ctx.max_hold_seconds // 60} min) at {pnl_pct:.4f}%"
                ),
                size_pct=Decimal("1"),
                override=True,
            )
        return None

    def check_entry(self, ctx: RiskContext, signal: Signal) -> RiskDecision:
        """
        Gate strategy intents. Forced exits should already have been applied.
        """
        if signal.intent == Intent.HOLD:
            return RiskDecision(
                allowed=True, intent=Intent.HOLD, reason="Hold", size_pct=Decimal("0")
            )

        if signal.intent == Intent.EXIT_LONG:
            if ctx.position_quantity <= 0:
                return RiskDecision(
                    allowed=False,
                    intent=Intent.HOLD,
                    reason="No position to exit",
                    size_pct=Decimal("0"),
                )
            return RiskDecision(
                allowed=True,
                intent=Intent.EXIT_LONG,
                reason=signal.reason or "Strategy exit",
                size_pct=Decimal("1"),
            )

        if signal.intent == Intent.EXIT_SHORT:
            if ctx.position_quantity >= 0:
                return RiskDecision(
                    allowed=False,
                    intent=Intent.HOLD,
                    reason="No short position to cover",
                    size_pct=Decimal("0"),
                )
            return RiskDecision(
                allowed=True,
                intent=Intent.EXIT_SHORT,
                reason=signal.reason or "Strategy cover",
                size_pct=Decimal("1"),
            )

        if signal.intent in ENTRY_INTENTS:
            short = signal.intent == Intent.ENTER_SHORT
            if (short and ctx.position_quantity > 0) or (not short and ctx.position_quantity < 0):
                return RiskDecision(
                    allowed=False,
                    intent=Intent.HOLD,
                    reason="Close the opposite position before entering",
                    size_pct=Decimal("0"),
                )
            if ctx.allocation <= 0:
                return RiskDecision(
                    allowed=False,
                    intent=Intent.HOLD,
                    reason="Zero allocation — cannot enter",
                    size_pct=Decimal("0"),
                )
            if ctx.mark_price <= 0:
                return RiskDecision(
                    allowed=False,
                    intent=Intent.HOLD,
                    reason="Invalid mark price",
                    size_pct=Decimal("0"),
                )

            # Drawdown from peak blocks new entries only (FR-043).
            if ctx.max_drawdown_pct is not None and ctx.peak_equity > 0:
                dd = (ctx.peak_equity - ctx.equity) / ctx.peak_equity * Decimal("100")
                if dd >= abs(ctx.max_drawdown_pct):
                    return RiskDecision(
                        allowed=False,
                        intent=Intent.HOLD,
                        reason=(
                            f"Drawdown {dd:.4f}% exceeds limit "
                            f"{abs(ctx.max_drawdown_pct)}% — new entries blocked"
                        ),
                        size_pct=Decimal("0"),
                    )

            # Position cap on notional deployed at entry, not marked value.
            # Leverage scales the cap (futures margin); spot leverage is 1.
            leverage = max(ctx.leverage or Decimal("1"), Decimal("1"))
            max_deploy = ctx.allocation * (ctx.max_position_pct / Decimal("100")) * leverage
            deployed = abs(ctx.position_quantity) * ctx.average_entry
            if ctx.position_quantity != 0 and ctx.average_entry > 0:
                headroom = max_deploy - deployed
            else:
                headroom = max_deploy

            if headroom <= 0:
                return RiskDecision(
                    allowed=False,
                    intent=Intent.HOLD,
                    reason=(
                        f"Position cap {ctx.max_position_pct}% of allocation already deployed"
                    ),
                    size_pct=Decimal("0"),
                )

            # Size as fraction of allocation, scaled by confidence (0–1).
            conf = max(Decimal("0"), min(Decimal("1"), signal.confidence))
            desired = headroom * conf
            size_pct = desired / ctx.allocation if ctx.allocation else Decimal("0")

            return RiskDecision(
                allowed=True,
                intent=signal.intent,
                reason=signal.reason or "Strategy entry",
                size_pct=size_pct,
            )

        return RiskDecision(
            allowed=False,
            intent=Intent.HOLD,
            reason=f"Unknown intent {signal.intent}",
            size_pct=Decimal("0"),
        )

    def evaluate(self, ctx: RiskContext, signal: Signal) -> RiskDecision:
        """Full path: forced exit first, then strategy check."""
        forced = self.forced_exit(ctx)
        if forced is not None:
            return forced
        return self.check_entry(ctx, signal)


def decide(
    risk: RiskManager,
    ctx: RiskContext,
    long_signal: Signal,
    short_signal: Signal | None = None,
    allow_short: bool = False,
) -> RiskDecision:
    """Pick one action from the long and short votes given the current position.

    Long-only bots (``allow_short`` False, no short position) behave exactly as
    before: ``risk.evaluate(ctx, long_signal)``.
    """
    forced = risk.forced_exit(ctx)
    if forced is not None:
        return forced
    short_signal = short_signal or Signal(Intent.HOLD, reason="Shorts disabled")
    if ctx.position_quantity < 0:
        # Always let an open short be covered, even if shorting was switched off.
        return risk.check_entry(ctx, short_signal)
    if ctx.position_quantity == 0 and allow_short and short_signal.intent == Intent.ENTER_SHORT \
            and long_signal.intent != Intent.ENTER_LONG:
        return risk.check_entry(ctx, short_signal)
    if ctx.position_quantity == 0 and allow_short and long_signal.intent == Intent.EXIT_LONG:
        # A bearish vote with nothing to sell isn't a rejection for a two-way bot.
        return RiskDecision(allowed=True, intent=Intent.HOLD,
                            reason=long_signal.reason or "Hold", size_pct=Decimal("0"))
    return risk.check_entry(ctx, long_signal)


def flip_after_exit(exited: Intent, long_signal: Signal, short_signal: Signal | None,
                    allow_short: bool) -> bool:
    """After a strategy exit, should the same tick open the opposite side?

    Crossover-style signals fire once, so without this a bot that exits a long
    on a bearish cross would never open the short that cross called for.
    """
    if exited == Intent.EXIT_LONG:
        return allow_short and short_signal is not None and \
            short_signal.intent == Intent.ENTER_SHORT
    if exited == Intent.EXIT_SHORT:
        return long_signal.intent == Intent.ENTER_LONG
    return False


def decision_to_dict(d: RiskDecision) -> dict[str, Any]:
    return {
        "allowed": d.allowed,
        "intent": d.intent.value if isinstance(d.intent, Intent) else d.intent,
        "reason": d.reason,
        "size_pct": str(d.size_pct),
        "override": d.override,
    }
