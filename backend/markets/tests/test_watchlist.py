"""Watchlist alerts: validation, evaluation per closed candle, firing rules."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.tests.test_grid import candles
from markets import watchlist as W
from markets.models import WatchAlert
from notifications.models import Kind, Notification

User = get_user_model()
D = Decimal
ABOVE = {"left": {"ind": "close"}, "op": ">", "right": {"value": 105}}


@pytest.fixture
def feed(monkeypatch):
    state = {"prices": [100, 101, 102], "calls": 0}

    def fake(venue, symbol, interval, limit=220):
        state["calls"] += 1
        return candles(state["prices"])

    monkeypatch.setattr(W, "fetch_candles", fake)
    return state


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="w@example.co.za", password="SecurePass1234!")


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def test_create_validation_and_crud(alice, feed):
    c = api(alice)
    r = c.post("/api/v1/watchlist/alerts/", {"symbol": "BTC/USDT", "interval": "1h",
                                            "condition": ABOVE, "note": "breakout"},
               format="json")
    assert r.status_code == 201 and r.data["description"] == "close > 105"
    for bad in ({"symbol": "NOPE/USDT", "condition": ABOVE},
                {"symbol": "BTC/USDT", "interval": "3h", "condition": ABOVE},
                {"symbol": "BTC/USDT", "condition": {"op": ">"}}):
        assert c.post("/api/v1/watchlist/alerts/", bad, format="json").status_code == 400
    aid = r.data["id"]
    assert c.patch(f"/api/v1/watchlist/alerts/{aid}/", {"active": False},
                   format="json").data["active"] is False
    other = User.objects.create_user(email="o@example.co.za", password="SecurePass1234!")
    assert api(other).delete(f"/api/v1/watchlist/alerts/{aid}/").status_code == 404
    r = c.post("/api/v1/watchlist/check/", {"symbol": "BTC/USDT", "condition": {
        "left": {"ind": "sma", "period": 2}, "op": "<", "right": {"value": 105}}},
        format="json")
    assert r.data["met"] is True and r.data["values"] == {"SMA(2)": 101.5}


def test_fires_once_per_candle_and_once_only(alice, feed):
    once = WatchAlert.objects.create(user=alice, symbol="BTC/USDT", condition=ABOVE)
    rep = WatchAlert.objects.create(user=alice, symbol="BTC/USDT", repeat=True,
                                    condition={"left": {"ind": "close"}, "op": "crosses_above",
                                               "right": {"value": 105}})
    out = W.run_checks()
    assert out == {"groups": 1, "checked": 2, "fired": 0, "errors": 0}
    assert feed["calls"] == 1  # one fetch for both alerts
    assert W.run_checks()["checked"] == 0  # same candle: skipped
    feed["prices"] = [100, 101, 102, 106]
    assert W.run_checks()["fired"] == 2
    once.refresh_from_db()
    rep.refresh_from_db()
    assert not once.active and rep.active and not rep.armed
    n = Notification.objects.filter(user=alice, kind=Kind.MARKET).first()
    assert "BTC/USDT" in n.title and "close 106" in n.body
    feed["prices"] = [100, 101, 102, 106, 104]  # cross condition false: re-arm
    W.run_checks()
    rep.refresh_from_db()
    assert rep.armed
    feed["prices"] = [100, 101, 102, 106, 104, 107]
    assert W.run_checks()["fired"] == 1  # repeat fires again, the one-off doesn't


def test_feed_errors_recorded(alice, monkeypatch):
    a = WatchAlert.objects.create(user=alice, symbol="BTC/USDT", condition=ABOVE)

    def boom(*args, **kw):
        raise OSError("venue down")

    monkeypatch.setattr(W, "fetch_candles", boom)
    assert W.run_checks()["errors"] == 1
    a.refresh_from_db()
    assert "venue down" in a.last_error
