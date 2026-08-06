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


class RiskManager:
    """Pure risk logic — no I/O. Easy to unit test exhaustively."""

    def forced_exit(self, ctx: RiskContext) -> RiskDecision | None:
        """
        Evaluate protective exits BEFORE the strategy votes (tick ordering).
        Stop-loss and take-profit override the strategy (FR-042).
        """
        if ctx.position_quantity <= 0 or ctx.average_entry <= 0:
            return None

        pnl_pct = (ctx.mark_price - ctx.average_entry) / ctx.average_entry * Decimal("100")

        if ctx.stop_loss_pct is not None and pnl_pct <= -abs(ctx.stop_loss_pct):
            return RiskDecision(
                allowed=True,
                intent=Intent.EXIT_LONG,
                reason=f"Stop-loss triggered at {pnl_pct:.4f}% (limit {-abs(ctx.stop_loss_pct)}%)",
                size_pct=Decimal("1"),
                override=True,
            )
        if ctx.take_profit_pct is not None and pnl_pct >= abs(ctx.take_profit_pct):
            return RiskDecision(
                allowed=True,
                intent=Intent.EXIT_LONG,
                reason=f"Take-profit triggered at {pnl_pct:.4f}% (limit {abs(ctx.take_profit_pct)}%)",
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

        if signal.intent == Intent.ENTER_LONG:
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

            # Position cap on capital deployed at entry, not marked value.
            max_deploy = ctx.allocation * (ctx.max_position_pct / Decimal("100"))
            deployed = ctx.position_quantity * ctx.average_entry
            if ctx.position_quantity > 0 and ctx.average_entry > 0:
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
                intent=Intent.ENTER_LONG,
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


def decision_to_dict(d: RiskDecision) -> dict[str, Any]:
    return {
        "allowed": d.allowed,
        "intent": d.intent.value if isinstance(d.intent, Intent) else d.intent,
        "reason": d.reason,
        "size_pct": str(d.size_pct),
        "override": d.override,
    }
