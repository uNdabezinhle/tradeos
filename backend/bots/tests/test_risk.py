"""RiskManager suite — highest-consequence code (doc 07)."""

from __future__ import annotations

from decimal import Decimal

from bots.risk import Intent, RiskContext, RiskManager, Signal

rm = RiskManager()


def _ctx(**overrides) -> RiskContext:
    base = dict(
        allocation=Decimal("10000"),
        cash=Decimal("10000"),
        position_quantity=Decimal("0"),
        average_entry=Decimal("0"),
        mark_price=Decimal("50000"),
        peak_equity=Decimal("10000"),
        equity=Decimal("10000"),
        max_position_pct=Decimal("25"),
        stop_loss_pct=Decimal("5"),
        take_profit_pct=Decimal("10"),
        max_drawdown_pct=Decimal("20"),
    )
    base.update(overrides)
    return RiskContext(**base)


class TestPositionCap:
    def test_blocks_entry_that_would_exceed_cap(self):
        # Already at 25% deployed
        ctx = _ctx(
            position_quantity=Decimal("0.05"),
            average_entry=Decimal("50000"),  # deployed = 2500 = 25%
        )
        d = rm.check_entry(ctx, Signal(Intent.ENTER_LONG, confidence=Decimal("1")))
        assert d.allowed is False
        assert "cap" in d.reason.lower() or "deployed" in d.reason.lower()

    def test_cap_uses_capital_deployed_not_marked_value(self):
        # Position appreciated past cap mark — not a breach for new sizing headroom calc
        # Deployed at entry = 0.02 * 40000 = 800 (8% of 10k); mark is higher
        ctx = _ctx(
            position_quantity=Decimal("0.02"),
            average_entry=Decimal("40000"),
            mark_price=Decimal("80000"),
            max_position_pct=Decimal("25"),
        )
        d = rm.check_entry(ctx, Signal(Intent.ENTER_LONG, confidence=Decimal("1")))
        assert d.allowed is True
        assert d.size_pct > 0


class TestStopLossTakeProfit:
    def test_stop_loss_fires_at_threshold_and_overrides_enter(self):
        ctx = _ctx(
            position_quantity=Decimal("0.1"),
            average_entry=Decimal("50000"),
            mark_price=Decimal("47500"),  # -5%
            stop_loss_pct=Decimal("5"),
        )
        # Strategy says enter; forced exit wins
        d = rm.evaluate(ctx, Signal(Intent.ENTER_LONG, confidence=Decimal("1")))
        assert d.intent == Intent.EXIT_LONG
        assert d.override is True
        assert "stop-loss" in d.reason.lower()

    def test_take_profit_overrides_strategy(self):
        ctx = _ctx(
            position_quantity=Decimal("0.1"),
            average_entry=Decimal("50000"),
            mark_price=Decimal("55000"),  # +10%
            take_profit_pct=Decimal("10"),
        )
        d = rm.evaluate(ctx, Signal(Intent.HOLD))
        assert d.intent == Intent.EXIT_LONG
        assert d.override is True
        assert "take-profit" in d.reason.lower()


class TestDrawdown:
    def test_drawdown_blocks_new_entries_not_exits(self):
        ctx = _ctx(
            peak_equity=Decimal("10000"),
            equity=Decimal("7500"),  # 25% DD
            max_drawdown_pct=Decimal("20"),
            position_quantity=Decimal("0.1"),
            average_entry=Decimal("50000"),
        )
        enter = rm.check_entry(ctx, Signal(Intent.ENTER_LONG))
        assert enter.allowed is False
        assert "drawdown" in enter.reason.lower()

        exit_d = rm.check_entry(ctx, Signal(Intent.EXIT_LONG, reason="strat exit"))
        assert exit_d.allowed is True
        assert exit_d.intent == Intent.EXIT_LONG


class TestZeroAllocation:
    def test_cannot_enter_with_zero_allocation(self):
        ctx = _ctx(allocation=Decimal("0"))
        d = rm.check_entry(ctx, Signal(Intent.ENTER_LONG))
        assert d.allowed is False
        assert "zero" in d.reason.lower() or "allocation" in d.reason.lower()


class TestHold:
    def test_hold_always_allowed(self):
        d = rm.check_entry(_ctx(), Signal(Intent.HOLD))
        assert d.allowed is True
        assert d.intent == Intent.HOLD
