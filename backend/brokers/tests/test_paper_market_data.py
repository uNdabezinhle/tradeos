"""Paper bots use a real price feed when one is wired; fills stay simulated."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from brokers.base import BrokerError, Candle, OrderSide, Quote
from brokers.paper import PaperBroker


class FakeFeed:
    def __init__(self, fail=False):
        self.fail = fail

    async def get_quote(self, symbol):
        if self.fail:
            raise BrokerError("down")
        return Quote(symbol=symbol, bid=Decimal("101000"), ask=Decimal("101010"), ts=1)

    async def get_candles(self, symbol, interval, limit=200):
        if self.fail:
            raise BrokerError("down")
        return [Candle(open=Decimal(p), high=Decimal(p), low=Decimal(p), close=Decimal(p),
                       volume=Decimal("1"), ts=i) for i, p in enumerate(["100", "105", "99"])]


def run(coro):
    return asyncio.run(coro)


def test_real_feed_quotes_candles_and_fills():
    b = PaperBroker(market_data=FakeFeed())
    assert run(b.get_quote("BTC/USDT")).ask == Decimal("101010")
    closes = [c.close for c in run(b.get_candles("BTC/USDT", "1h", 3))]
    assert closes == [Decimal("100"), Decimal("105"), Decimal("99")]
    r = run(b.place_order(symbol="BTC/USDT", side=OrderSide.BUY,
                          quantity=Decimal("0.01"), client_order_id="x1"))
    assert r.price >= Decimal("101010")  # buys at the real ask or worse


def test_feed_failure_falls_back_to_synthetic():
    b = PaperBroker(market_data=FakeFeed(fail=True))
    assert run(b.get_quote("BTC/USDT")).mid == Decimal("90000")
    assert len(run(b.get_candles("BTC/USDT", "1h", 5))) == 5


def test_explicit_quotes_win_and_non_usdt_stays_synthetic():
    b = PaperBroker(market_data=FakeFeed())
    b.set_quote(Quote(symbol="BTC/USDT", bid=Decimal("1"), ask=Decimal("2"), ts=1))
    assert run(b.get_quote("BTC/USDT")).bid == Decimal("1")
    assert run(b.get_quote("EUR/USD")).ask != Decimal("101010")


def test_registry_wires_binance_outside_tests(settings):
    from brokers import registry
    from brokers.binance import BinancePublicAdapter

    assert registry.build_adapter("paper", "shadow")._market_data is None  # tests: offline
    settings.TESTING = False
    settings.PAPER_MARKET_DATA = "binance"
    feed = registry.build_adapter("paper", "shadow")._market_data
    assert isinstance(feed, BinancePublicAdapter) and "api.binance.com" in feed.base_url
    settings.PAPER_MARKET_DATA = ""
    assert registry.build_adapter("paper", "shadow")._market_data is None
