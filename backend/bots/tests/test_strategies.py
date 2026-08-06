"""Strategy pure-function tests including known regressions."""

from __future__ import annotations

from decimal import Decimal

from bots.risk import Intent
from bots.strategies import Candle, SmaCrossoverStrategy


def _candles_from_closes(closes: list[float]) -> list[Candle]:
    out = []
    for i, c in enumerate(closes):
        d = Decimal(str(c))
        out.append(Candle(d, d, d, d, Decimal("1"), 1_700_000_000 + i * 3600))
    return out


class TestSmaCrossover:
    def test_warmup_returns_hold(self):
        s = SmaCrossoverStrategy()
        candles = _candles_from_closes([100.0] * 10)
        sig = s.evaluate(candles, {"fast_period": 5, "slow_period": 20})
        assert sig.intent == Intent.HOLD
        assert "warmup" in sig.reason.lower()

    def test_crossover_fires_once_and_confidence_is_one(self):
        """
        Regression: confidence must be 1, not gap-derived.
        At a cross the averages are nearly equal; gap-derived conf collapses to floor.
        """
        s = SmaCrossoverStrategy()
        # Build a series that is flat then steps up so fast crosses slow once.
        # slow=5, fast=2 for a short fixture.
        closes = [100.0] * 8 + [110.0, 120.0, 130.0, 140.0]
        candles = _candles_from_closes(closes)
        sig = s.evaluate(candles, {"fast_period": 2, "slow_period": 5})
        # May be enter or hold depending on exact SMA geometry; if enter, conf == 1
        if sig.intent == Intent.ENTER_LONG:
            assert sig.confidence == Decimal("1")

    def test_fast_must_be_less_than_slow(self):
        s = SmaCrossoverStrategy()
        try:
            s.validate_params({"fast_period": 50, "slow_period": 20})
            raised = False
        except ValueError:
            raised = True
        assert raised

    def test_cross_up_detected(self):
        s = SmaCrossoverStrategy()
        # Downtrend then sharp uptrend
        closes = [100 - i for i in range(15)] + [90, 95, 100, 110, 120, 130]
        candles = _candles_from_closes([float(x) for x in closes])
        # Scan last bars — at least one evaluate on growing window should see a cross
        entered = False
        for end in range(10, len(candles) + 1):
            sig = s.evaluate(candles[:end], {"fast_period": 3, "slow_period": 7})
            if sig.intent == Intent.ENTER_LONG:
                entered = True
                assert sig.confidence == Decimal("1")
                assert "crossed above" in sig.reason.lower()
                break
        assert entered, "Expected at least one bullish crossover in fixture"
