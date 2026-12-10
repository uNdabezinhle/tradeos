"""Market catalogue and /markets/ endpoint."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from bots.tasks import _load_candles
from brokers.markets import CATALOGUE, find_market, markets_for
from brokers.paper import PaperBroker

User = get_user_model()


@pytest.fixture
def client(db):
    cache.clear()
    user = User.objects.create_user(email="markets@example.co.za", password="SecurePass1234!")
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_every_venue_has_many_unique_pairs():
    for venue, markets in CATALOGUE.items():
        symbols = [m.symbol for m in markets]
        assert len(symbols) >= 10, venue
        assert len(symbols) == len(set(symbols)), venue
        assert all(s.count("/") == 1 for s in symbols)


def test_step_size_scales_with_price():
    assert find_market("BTC/USDT").step_size == Decimal("0.000001")
    assert find_market("DOGE/USDT").step_size == Decimal("0.1")
    assert find_market("SHIB/USDT").step_size == Decimal("1")
    # a step is worth no more than ~10 cents for coins over $1
    for m in markets_for("binance"):
        if m.ref_price > 1:
            assert m.step_size * m.ref_price <= Decimal("0.1")


def test_paper_broker_quotes_new_pairs_near_reference():
    broker = PaperBroker()
    symbols = {s.symbol for s in asyncio.run(broker.get_symbols())}
    assert {"SOL/USDT", "PAXG/USDT", "PEPE/USDT"} <= symbols
    q = asyncio.run(broker.get_quote("SOL/USDT"))
    assert abs(q.mid - Decimal("180")) < 1


def test_synthetic_backtest_series_differs_per_pair():
    btc = _load_candles({"symbol": "BTC/USDT", "bars": 50, "use_synthetic": True})
    sol = _load_candles({"symbol": "SOL/USDT", "bars": 50, "use_synthetic": True})
    assert btc[0].open == Decimal("50000")  # historical default unchanged
    assert abs(sol[0].open - Decimal("180")) < 10


def test_markets_endpoint_marks_availability(client):
    with patch("bots.views._fetch_listed", return_value={"BTC/USDT", "ETH/USDT"}):
        res = client.get("/api/v1/markets/?venue=binance")
    assert res.status_code == 200
    by_symbol = {m["symbol"]: m for m in res.data["markets"]}
    assert res.data["checked"] is True
    assert by_symbol["BTC/USDT"]["available"] is True
    assert by_symbol["SOL/USDT"]["available"] is False
    assert {v["key"] for v in res.data["venues"]} == set(CATALOGUE)


def test_markets_endpoint_survives_venue_outage(client):
    with patch("bots.views._fetch_listed", side_effect=RuntimeError("down")):
        res = client.get("/api/v1/markets/?venue=luno")
    assert res.status_code == 200
    assert res.data["checked"] is False
    assert all(m["available"] is None for m in res.data["markets"])


def test_markets_endpoint_paper_and_unknown(client):
    res = client.get("/api/v1/markets/?venue=paper")
    assert all(m["available"] for m in res.data["markets"])
    assert client.get("/api/v1/markets/?venue=nope").status_code == 400
    assert client.get("/api/v1/markets/?venue=alpaca").data["checked"] is False


def test_markets_requires_auth(db):
    assert APIClient().get("/api/v1/markets/").status_code == 401
