"""Luno vs Binance premium: maths, sampling, alerts, API."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from markets import premium as P
from markets.models import PremiumAlert, PremiumSample
from notifications.models import Kind, Notification

User = get_user_model()
D = Decimal


def test_compute_premium_and_edges():
    # Luno 1.98m, Binance 100k USDT, USDT/ZAR 18: fair = 1.8m → +10%
    v = P.compute("BTC", (D("1979000"), D("1981000")), (D("99990"), D("100010")),
                  (D("17.99"), D("18.01")))
    assert v["premium_pct"] == D("10.0000")
    assert v["edge_sell_luno_pct"] < v["premium_pct"]  # crossing spreads costs a bit
    assert v["edge_sell_binance_pct"] < 0
    with pytest.raises(ValueError):
        P.compute("BTC", (D("0"), D("1")), (D("1"), D("1")), (D("1"), D("1")))


@pytest.fixture
def prices(monkeypatch):
    book = {"USDTZAR": (D("18"), D("18")), "XBTZAR": (D("1890000"), D("1890000")),
            "ETHZAR": (D("54000"), D("54000"))}
    binance = {"BTCUSDT": (D("100000"), D("100000")), "ETHUSDT": (D("3000"), D("3000"))}
    monkeypatch.setattr(P, "_luno", lambda pair: book[pair])
    monkeypatch.setattr(P, "_binance", lambda sym: binance[sym])
    return book


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="p@example.co.za", password="SecurePass1234!")


def test_sample_and_alert_rearm(prices, alice):
    a = PremiumAlert.objects.create(user=alice, asset="BTC", direction="above",
                                    threshold_pct=D("4"))
    out = P.sample()
    assert {s.asset: s.premium_pct for s in out} == {"BTC": D("5.0000"), "ETH": D("0.0000")}
    assert Notification.objects.filter(user=alice, kind=Kind.MARKET).count() == 1
    P.sample()  # still above: no repeat
    assert Notification.objects.filter(user=alice, kind=Kind.MARKET).count() == 1
    prices["XBTZAR"] = (D("1818000"), D("1818000"))  # +1%: re-arms
    P.sample()
    a.refresh_from_db()
    assert a.armed
    prices["XBTZAR"] = (D("1900000"), D("1900000"))
    P.sample()
    assert Notification.objects.filter(user=alice, kind=Kind.MARKET).count() == 2


def test_sample_survives_venue_failure(monkeypatch, db):
    def boom(pair):
        raise OSError("down")
    monkeypatch.setattr(P, "_luno", boom)
    assert P.sample() == []


def test_api_summary_and_alert_crud(prices, alice):
    for i, pct in enumerate(["1.5", "2.5", "3.5"]):
        PremiumSample.objects.create(
            asset="BTC", luno_bid=1, luno_ask=1, binance_bid=1, binance_ask=1, usdtzar_bid=18,
            usdtzar_ask=18, premium_pct=D(pct), edge_sell_luno_pct=D(pct) - D("0.2"),
            edge_sell_binance_pct=-D(pct), taken_at=timezone.now() - timedelta(hours=3 - i))
    c = APIClient()
    c.force_authenticate(alice)
    r = c.get("/api/v1/premium/?asset=btc&hours=24").data
    assert r["current"]["premium_pct"] == "3.5000" and r["stats"]["avg_pct"] == "2.50"
    assert r["stats"]["current_percentile"] == 67 and len(r["history"]) == 3
    assert r["current"]["net_edge_estimate_pct"] == "2.30"  # 3.3 gross − 1.0 assumed costs
    assert "exchange-control" in r["note"]
    assert c.get("/api/v1/premium/?asset=DOGE").status_code == 400
    r = c.post("/api/v1/premium/alerts/", {"asset": "BTC", "direction": "below",
                                          "threshold_pct": "-1"}, format="json")
    assert r.status_code == 201
    assert c.post("/api/v1/premium/alerts/", {"asset": "BTC", "direction": "x",
                                             "threshold_pct": "1"}, format="json").status_code == 400
    assert len(c.get("/api/v1/premium/").data["alerts"]) == 1
    assert c.delete(f"/api/v1/premium/alerts/{r.data['id']}/").status_code == 204


def test_prune(db):
    PremiumSample.objects.create(asset="BTC", luno_bid=1, luno_ask=1, binance_bid=1,
                                 binance_ask=1, usdtzar_bid=1, usdtzar_ask=1, premium_pct=0,
                                 edge_sell_luno_pct=0, edge_sell_binance_pct=0,
                                 taken_at=timezone.now() - timedelta(days=100))
    assert P.prune() == 1
