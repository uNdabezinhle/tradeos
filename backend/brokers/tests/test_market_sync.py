"""Full market lists: parsing each venue, storing, searching, MetaTrader round-trip."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from brokers import market_sync
from brokers.market_sync import _binance_rows, mt_row, sync_public
from brokers.metatrader import to_mt_symbol
from brokers.models import MarketSync, VenueMarket

User = get_user_model()

BINANCE = {"symbols": [
    {"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT"},
    {"symbol": "XYZUSDT", "status": "TRADING", "baseAsset": "XYZ", "quoteAsset": "USDT"},
    {"symbol": "ETHBTC", "status": "TRADING", "baseAsset": "ETH", "quoteAsset": "BTC"},
    {"symbol": "OLDUSDT", "status": "BREAK", "baseAsset": "OLD", "quoteAsset": "USDT"},
]}
FUTURES = {"symbols": [
    {"symbol": "BTCUSDT", "status": "TRADING", "contractType": "PERPETUAL",
     "baseAsset": "BTC", "quoteAsset": "USDT"},
    {"symbol": "BTCUSDT_250328", "status": "TRADING", "contractType": "CURRENT_QUARTER",
     "baseAsset": "BTC", "quoteAsset": "USDT"},
]}


class _Resp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError("bad", request=None, response=None)


def test_binance_parsing():
    rows = _binance_rows(BINANCE, usdt_only=False, futures=False)
    assert {r["symbol"] for r in rows} == {"BTC/USDT", "XYZ/USDT", "ETH/BTC"}
    assert next(r for r in rows if r["symbol"] == "ETH/BTC")["category"] == "BTC pairs"
    usdt = _binance_rows(BINANCE, usdt_only=True, futures=False)
    assert {r["symbol"] for r in usdt} == {"BTC/USDT", "XYZ/USDT"}
    perps = _binance_rows(FUTURES, usdt_only=False, futures=True)
    assert [r["symbol"] for r in perps] == ["BTC/USDT"]


@pytest.mark.parametrize("raw,suffix,symbol,category", [
    ("EURUSD", "", "EUR/USD", "Forex majors"),
    ("USDZAR.m", ".m", "USD/ZAR", "Forex (ZAR)"),
    ("EURNZD", "", "EUR/NZD", "Forex crosses & exotics"),
    ("XAUUSD", "", "XAU/USD", "Metals"),
    ("GER40", "", "GER40/CFD", "Indices"),
    ("NGAS", "", "NGAS/CFD", "Energy"),
    ("BTCUSD", "", "BTCUSD/CFD", "Crypto CFDs"),
])
def test_metatrader_symbols_round_trip(raw, suffix, symbol, category):
    row = mt_row(raw, suffix)
    assert row["symbol"] == symbol and row["category"] == category
    # The app symbol maps back to the broker's own name (+ the user's suffix)
    assert to_mt_symbol(row["symbol"], suffix) == raw.upper() if not suffix else raw


def test_metatrader_other_suffix_is_skipped():
    assert mt_row("EURUSD.pro", ".m") is None


@pytest.mark.django_db
def test_sync_public_stores_and_replaces(monkeypatch):
    monkeypatch.setattr(market_sync.httpx, "get", lambda url, timeout: _Resp(BINANCE))
    assert sync_public("binance") == 3
    assert sync_public("paper") == 2  # USDT only
    assert VenueMarket.objects.filter(venue="binance", owner=None).count() == 3
    # A second sync replaces rather than duplicates
    assert sync_public("binance") == 3
    assert VenueMarket.objects.filter(venue="binance", owner=None).count() == 3
    assert MarketSync.objects.get(venue="binance", owner=None).ok is True


@pytest.mark.django_db
def test_sync_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(market_sync.httpx, "get", lambda url, timeout: _Resp({}, 503))
    with pytest.raises(market_sync.SyncError):
        sync_public("luno")
    assert MarketSync.objects.get(venue="luno", owner=None).ok is False


@pytest.mark.django_db
def test_luno_parsing(monkeypatch):
    data = {"markets": [
        {"market_id": "XBTZAR", "trading_status": "ACTIVE", "base_currency": "XBT",
         "counter_currency": "ZAR"},
        {"market_id": "ETHXBT", "trading_status": "ACTIVE", "base_currency": "ETH",
         "counter_currency": "XBT"},
        {"market_id": "OLDZAR", "trading_status": "DISABLED", "base_currency": "OLD",
         "counter_currency": "ZAR"},
    ]}
    monkeypatch.setattr(market_sync.httpx, "get", lambda url, timeout: _Resp(data))
    assert sync_public("luno") == 2
    assert set(VenueMarket.objects.filter(venue="luno").values_list("symbol", flat=True)) == {
        "BTC/ZAR", "ETH/XBT"}


@pytest.fixture
def client_user():
    user = User.objects.create_user(email="mk@example.co.za", password="SecurePass1234!")
    c = APIClient()
    c.force_authenticate(user)
    return c, user


@pytest.mark.django_db
def test_markets_api_popular_then_search(monkeypatch, client_user):
    c, _ = client_user
    monkeypatch.setattr(market_sync.httpx, "get", lambda url, timeout: _Resp(BINANCE))
    sync_public("binance")
    d = c.get("/api/v1/markets/?venue=binance").data
    assert d["full"]["status"] == "ok" and d["full"]["count"] == 3
    assert all(m["popular"] for m in d["markets"])
    btc = next(m for m in d["markets"] if m["symbol"] == "BTC/USDT")
    assert btc["available"] is True
    eth = next(m for m in d["markets"] if m["symbol"] == "ETH/USDT")
    assert eth["available"] is False  # not in the (sample) venue list
    # Search reaches pairs outside the popular list
    s = c.get("/api/v1/markets/?venue=binance&q=XYZ").data
    assert [m["symbol"] for m in s["markets"]] == ["XYZ/USDT"]
    assert s["markets"][0]["popular"] is False
    cat = c.get("/api/v1/markets/?venue=binance&category=BTC pairs").data
    assert [m["symbol"] for m in cat["markets"]] == ["ETH/BTC"]
    assert {"name": "BTC pairs", "count": 1} in d["categories"]


@pytest.mark.django_db
def test_markets_api_without_full_list_kicks_sync(monkeypatch, client_user):
    c, _ = client_user
    kicked = []
    monkeypatch.setattr("bots.views._kick_public_sync", lambda v: kicked.append(v))
    monkeypatch.setattr("bots.views._venue_listed_symbols", lambda v: None)
    d = c.get("/api/v1/markets/?venue=luno").data
    assert d["full"]["status"] == "syncing" and kicked == ["luno"]
    assert len(d["markets"]) > 0  # popular list still works


@pytest.mark.django_db
def test_user_venue_needs_key_then_syncs(monkeypatch, client_user):
    from accounts.crypto import encrypt_credentials
    from accounts.models import VenueCredential

    c, user = client_user
    d = c.get("/api/v1/markets/?venue=metatrader").data
    assert d["full"]["status"] == "needs_key"
    VenueCredential.objects.create(
        user=user, venue="metatrader", label="main",
        ciphertext=encrypt_credentials("token", "acct", {"region": "london",
                                                         "symbol_suffix": ".m"}))

    async def fake_fetch(secrets):
        assert secrets["extra"]["symbol_suffix"] == ".m"
        return [mt_row(s, ".m") for s in ("EURUSD.m", "USDZAR.m", "GER40.m")], 2

    monkeypatch.setattr(market_sync, "fetch_metatrader", fake_fetch)
    r = c.post("/api/v1/markets/sync/", {"venue": "metatrader"}, format="json")
    assert r.status_code == 200 and r.data["count"] == 3 and r.data["skipped"] == 2
    s = c.get("/api/v1/markets/?venue=metatrader&q=ZAR").data
    assert "USD/ZAR" in [m["symbol"] for m in s["markets"]]
    # Lists are per user
    other = User.objects.create_user(email="mk2@example.co.za", password="SecurePass1234!")
    c2 = APIClient()
    c2.force_authenticate(other)
    assert c2.get("/api/v1/markets/?venue=metatrader&q=ZAR").data["markets"] == []
