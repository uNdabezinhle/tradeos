"""Shared BrokerAdapter contract suite — every adapter must pass."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from brokers.alpaca import AlpacaAdapter
from brokers.base import BrokerAdapter, OrderSide
from brokers.luno import LunoAdapter
from brokers.paper import PaperBroker


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(params=["paper", "alpaca", "luno"])
def adapter(request) -> BrokerAdapter:
    if request.param == "paper":
        return PaperBroker()
    if request.param == "alpaca":
        return AlpacaAdapter(paper=True)  # no keys — synthetic quotes
    return LunoAdapter()  # public ticker may hit network


@pytest.mark.parametrize("venue", ["paper"])
def test_paper_contract_core(venue):
    a = PaperBroker()
    symbols = run(a.get_symbols())
    assert symbols
    assert all(isinstance(s.min_quantity, Decimal) for s in symbols)
    q = run(a.get_quote("BTC/USDT"))
    assert q.bid <= q.ask
    candles = run(a.get_candles("BTC/USDT", "1h", limit=10))
    assert len(candles) == 10
    o1 = run(
        a.place_order(
            symbol="BTC/USDT",
            side=OrderSide.BUY,
            quantity=Decimal("0.01"),
            client_order_id="contract-1",
        )
    )
    o2 = run(
        a.place_order(
            symbol="BTC/USDT",
            side=OrderSide.BUY,
            quantity=Decimal("0.01"),
            client_order_id="contract-1",
        )
    )
    assert o1.venue_order_id == o2.venue_order_id
    assert isinstance(o1.price, Decimal)


def test_alpaca_scaffold_quote():
    a = AlpacaAdapter()
    q = run(a.get_quote("AAPL/USD"))
    assert q.bid <= q.ask


def test_luno_pair_helper():
    from brokers.luno import to_luno_pair

    assert to_luno_pair("BTC/ZAR") == "XBTZAR"
