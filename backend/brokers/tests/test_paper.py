"""Paper fill model — never better than touch; idempotent orders."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from brokers.base import OrderSide, Quote
from brokers.paper import PaperBroker, assert_fill_not_better_than_touch


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def paper():
    b = PaperBroker()
    b.set_quote(
        Quote(
            symbol="BTC/USDT",
            bid=Decimal("50000"),
            ask=Decimal("50010"),
            ts=1_700_000_000,
        )
    )
    return b


class TestFillModel:
    def test_buy_never_better_than_ask(self, paper):
        order = run(
            paper.place_order(
                symbol="BTC/USDT",
                side=OrderSide.BUY,
                quantity=Decimal("0.01"),
                client_order_id="buy-1",
            )
        )
        quote = run(paper.get_quote("BTC/USDT"))
        assert_fill_not_better_than_touch(OrderSide.BUY, order.price, quote)
        assert order.price >= quote.ask

    def test_sell_never_better_than_bid(self, paper):
        order = run(
            paper.place_order(
                symbol="BTC/USDT",
                side=OrderSide.SELL,
                quantity=Decimal("0.01"),
                client_order_id="sell-1",
            )
        )
        quote = run(paper.get_quote("BTC/USDT"))
        assert_fill_not_better_than_touch(OrderSide.SELL, order.price, quote)
        assert order.price <= quote.bid

    def test_idempotent_client_order_id(self, paper):
        o1 = run(
            paper.place_order(
                symbol="BTC/USDT",
                side=OrderSide.BUY,
                quantity=Decimal("0.01"),
                client_order_id="same-id",
            )
        )
        o2 = run(
            paper.place_order(
                symbol="BTC/USDT",
                side=OrderSide.BUY,
                quantity=Decimal("0.01"),
                client_order_id="same-id",
            )
        )
        assert o1.venue_order_id == o2.venue_order_id
        assert o1.price == o2.price

    def test_fee_positive(self, paper):
        order = run(
            paper.place_order(
                symbol="BTC/USDT",
                side=OrderSide.BUY,
                quantity=Decimal("0.1"),
                client_order_id="fee-1",
            )
        )
        assert order.fee > 0


def test_impact_is_per_notional_not_per_unit():
    """1M PEPE (~$10) must not slip like 1M BTC; same dollar size, same impact."""
    import asyncio
    from decimal import Decimal as D

    from brokers.base import OrderSide, Quote
    from brokers.paper import PaperBroker

    b = PaperBroker()
    b.set_quote(Quote(symbol="PEPE/USDT", bid=D("0.00001"), ask=D("0.00001"), ts=0))
    b.set_quote(Quote(symbol="BTC/USDT", bid=D("100000"), ask=D("100000"), ts=0))
    pepe = asyncio.run(b.place_order(symbol="PEPE/USDT", side=OrderSide.BUY,
                                     quantity=D("1000000"), client_order_id="p"))
    btc = asyncio.run(b.place_order(symbol="BTC/USDT", side=OrderSide.BUY,
                                    quantity=D("0.0001"), client_order_id="b"))
    slip = lambda o, ref: (o.price - ref) / ref  # noqa: E731
    assert slip(pepe, D("0.00001")) < D("0.0001")
    assert abs(slip(pepe, D("0.00001")) - slip(btc, D("100000"))) < D("0.000001")
