"""Donchian, Bollinger and DCA strategies + backtest add-on parity."""

from __future__ import annotations

from decimal import Decimal

import pytest

from bots.backtest import generate_synthetic_candles, run_backtest
from bots.risk import Intent
from bots.strategies import (
    STRATEGY_REGISTRY,
    BollingerMeanReversionStrategy,
    Candle,
    DcaAccumulateStrategy,
    DonchianBreakoutStrategy,
    list_strategies,
)
from brokers.base import Candle as BrokerCandle

TS0 = 1_700_000_000


def _candles(closes, highs=None, lows=None, step=3600):
    out = []
    for i, c in enumerate(closes):
        d = Decimal(str(c))
        h = Decimal(str(highs[i])) if highs else d
        lo = Decimal(str(lows[i])) if lows else d
        out.append(Candle(d, h, lo, d, Decimal("1"), TS0 + i * step))
    return out


def test_registered_and_listed():
    keys = {s["key"] for s in list_strategies()}
    assert {"donchian_breakout", "bollinger_mean_reversion", "dca_accumulate"} <= keys
    for key in keys:
        strat = STRATEGY_REGISTRY[key]
        # Defaults alone must validate (the app pre-fills them)
        strat.validate_params({})


class TestDonchian:
    s = DonchianBreakoutStrategy()
    params = {"entry_period": 5, "exit_period": 3}

    def test_warmup(self):
        assert self.s.evaluate(_candles([100] * 5), self.params).intent == Intent.HOLD

    def test_breakout_above_prior_high(self):
        closes = [100, 101, 102, 101, 100, 99, 103]
        sig = self.s.evaluate(_candles(closes), self.params)
        assert sig.intent == Intent.ENTER_LONG
        assert "broke above" in sig.reason

    def test_current_bar_does_not_count_in_channel(self):
        # Equal to prior high is not a breakout
        closes = [100, 101, 102, 101, 100, 99, 102]
        assert self.s.evaluate(_candles(closes), self.params).intent == Intent.HOLD

    def test_exit_below_prior_low(self):
        closes = [100, 101, 102, 101, 100, 99, 98.5]
        sig = self.s.evaluate(_candles(closes), self.params)
        assert sig.intent == Intent.EXIT_LONG

    def test_uses_highs_and_lows_not_closes(self):
        closes = [100, 100, 100, 100, 100, 100, 104]
        highs = [100, 100, 105, 100, 100, 100, 104]
        sig = self.s.evaluate(_candles(closes, highs=highs), self.params)
        assert sig.intent == Intent.HOLD  # 104 < prior high 105


class TestBollinger:
    s = BollingerMeanReversionStrategy()
    params = {"period": 5, "num_std": 1.0}

    def test_warmup(self):
        assert self.s.evaluate(_candles([100] * 4), self.params).intent == Intent.HOLD

    def test_enter_below_lower_band(self):
        sig = self.s.evaluate(_candles([100, 101, 100, 101, 90]), self.params)
        assert sig.intent == Intent.ENTER_LONG
        assert "lower band" in sig.reason

    def test_exit_at_middle_band(self):
        sig = self.s.evaluate(_candles([90, 92, 94, 96, 98]), self.params)
        assert sig.intent == Intent.EXIT_LONG

    def test_flat_series_never_enters(self):
        sig = self.s.evaluate(_candles([100] * 10), self.params)
        assert sig.intent != Intent.ENTER_LONG

    def test_param_bounds(self):
        with pytest.raises(ValueError):
            self.s.validate_params({"period": 20, "num_std": 9})


class TestDca:
    s = DcaAccumulateStrategy()

    def test_buys_on_schedule_with_tranche_confidence(self):
        params = {"every_n_bars": 4, "tranche_pct": 25}
        buys = []
        candles = _candles([100] * 20)
        for end in range(2, 21):
            sig = self.s.evaluate(candles[:end], params)
            if sig.intent == Intent.ENTER_LONG:
                buys.append(candles[end - 1].ts)
                assert sig.confidence == Decimal("0.25")
            assert sig.intent != Intent.EXIT_LONG  # DCA never sells on signal
        gaps = {b - a for a, b in zip(buys, buys[1:], strict=False)}
        assert gaps == {4 * 3600}

    def test_schedule_depends_on_timestamp_not_window_length(self):
        """Backtest and shadow see different window lengths; same candle → same answer."""
        params = {"every_n_bars": 3, "tranche_pct": 10}
        candles = _candles([100] * 30)
        full = self.s.evaluate(candles[:25], params).intent
        tail = self.s.evaluate(candles[20:25], params).intent
        assert full == tail

    def test_needs_two_candles(self):
        assert self.s.evaluate(_candles([100]), {}).intent == Intent.HOLD


# --------------------------------------------------------------- backtest parity
def _broker_candles(n=300, seed=3):
    return generate_synthetic_candles(n=n, seed=seed)


@pytest.mark.parametrize(
    "key,params",
    [
        ("donchian_breakout", {"entry_period": 20, "exit_period": 10}),
        ("bollinger_mean_reversion", {"period": 20, "num_std": 2.0}),
        ("dca_accumulate", {"every_n_bars": 12, "tranche_pct": 20}),
    ],
)
def test_backtest_runs_for_new_strategies(key, params):
    result = run_backtest(
        strategy_key=key,
        strategy_params=params,
        symbol="BTC/USDT",
        candles=_broker_candles(),
        allocation=Decimal("10000"),
        stop_loss_pct=None,
    )
    assert result.mode == "SIMULATED"
    assert len(result.equity_curve) == 300
    assert result.metrics["trades"] > 0


def test_backtest_adds_to_position_within_cap():
    """DCA builds a position across several buys; total cost never exceeds the cap."""
    candles = [
        BrokerCandle(
            open=Decimal("100"),
            high=Decimal("100"),
            low=Decimal("100"),
            close=Decimal("100"),
            volume=Decimal("1"),
            ts=TS0 + i * 3600,
        )
        for i in range(60)
    ]
    result = run_backtest(
        strategy_key="dca_accumulate",
        strategy_params={"every_n_bars": 5, "tranche_pct": 50},
        symbol="X",
        candles=candles,
        allocation=Decimal("10000"),
        max_position_pct=Decimal("40"),
        stop_loss_pct=None,
    )
    buys = [t for t in result.trades if t["side"] == "buy"]
    assert len(buys) >= 3
    deployed = sum(Decimal(t["quantity"]) * Decimal(t["price"]) for t in buys)
    assert deployed <= Decimal("4000")
    # Each tranche is half of the remaining cap, so sizes shrink
    sizes = [Decimal(t["quantity"]) for t in buys]
    assert all(b < a for a, b in zip(sizes, sizes[1:], strict=False))
