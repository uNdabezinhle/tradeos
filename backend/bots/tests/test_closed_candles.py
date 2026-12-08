"""Engine evaluates strategies on closed candles only (no forming bar)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from bots.engine import closed_candles

NOW = 1_700_010_000


def _c(ts):
    return SimpleNamespace(ts=ts)


def test_forming_bar_is_dropped():
    # 1h bars; the last one opened 20 minutes ago and is still forming
    candles = [_c(NOW - 3 * 3600), _c(NOW - 2 * 3600), _c(NOW - 1200)]
    out = closed_candles(candles, "1h", NOW)
    assert [c.ts for c in out] == [NOW - 3 * 3600, NOW - 2 * 3600]


def test_closed_series_untouched():
    candles = [_c(NOW - 2 * 3600), _c(NOW - 3600)]  # last closed exactly now
    assert closed_candles(candles, "1h", NOW) == candles


@pytest.mark.parametrize("interval,step", [("1m", 60), ("15m", 900), ("4h", 14400), ("1d", 86400)])
def test_respects_interval(interval, step):
    forming = [_c(NOW - 2 * step), _c(NOW - step // 2)]
    closed = [_c(NOW - 2 * step), _c(NOW - step)]
    assert len(closed_candles(forming, interval, NOW)) == 1
    assert len(closed_candles(closed, interval, NOW)) == 2


def test_empty_and_unknown_interval():
    assert closed_candles([], "1h", NOW) == []
    # Unknown interval falls back to 1h like the tick scheduler
    assert len(closed_candles([_c(NOW - 600)], "7m", NOW)) == 0


@pytest.mark.django_db
def test_tick_ignores_forming_candle(monkeypatch):
    """A spike that exists only in the forming bar must not trigger an entry."""
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from bots.engine import run_tick_sync
    from bots.models import Bot, Trade
    from brokers.base import Candle, Quote

    now = int(timezone.now().timestamp())
    hour = now // 3600 * 3600
    flat = [
        Candle(Decimal("100"), Decimal("100"), Decimal("100"), Decimal("100"), Decimal("1"),
               hour - (40 - i) * 3600)
        for i in range(40)
    ]
    # Forming bar (opened this hour) breaks far above the 20-bar high
    forming = Candle(Decimal("100"), Decimal("150"), Decimal("100"), Decimal("150"),
                     Decimal("1"), hour)

    class FakeAdapter:
        async def get_candles(self, symbol, interval, limit=200):
            return flat + [forming]

        async def get_quote(self, symbol):
            return Quote(symbol=symbol, bid=Decimal("149.9"), ask=Decimal("150.1"), ts=now)

        async def place_order(self, **kw):
            raise AssertionError("must not trade on a forming candle")

    monkeypatch.setattr("bots.engine._build_adapter_for_bot", lambda bot: FakeAdapter())
    user = get_user_model().objects.create_user(email="cc@example.co.za", password="x" * 12)
    bot = Bot.objects.create(
        owner=user, name="cc", venue="binance", symbol="BTC/USDT", interval="1h",
        # SMA(2) crosses SMA(5) only if the forming bar's 150 close is used
        strategy_key="sma_crossover", strategy_params={"fast_period": 2, "slow_period": 5},
        allocation=Decimal("1000"), execution_mode=Bot.ExecutionMode.SHADOW,
        status=Bot.Status.RUNNING,
    )
    result = run_tick_sync(bot.id)
    assert result["ok"] is True
    assert result["intent"] == "hold"
    assert not Trade.objects.filter(bot=bot).exists()
