"""Demo Luno/Binance gap bot: maths, transit delay, live stepping, API."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from markets import gap as G
from markets import premium as P
from markets.models import GapBot, GapCycle, PremiumSample

User = get_user_model()
D = Decimal
T0 = timezone.now() - timedelta(days=1)


def sample(minute, luno, binance=100000, fx=18, asset="BTC", save=False):
    luno, binance, fx = D(str(luno)), D(str(binance)), D(str(fx))
    vals = P.compute(asset, (luno, luno), (binance, binance), (fx, fx))
    kw = dict(asset=asset, luno_bid=luno, luno_ask=luno, binance_bid=binance,
              binance_ask=binance, usdtzar_bid=fx, usdtzar_ask=fx,
              taken_at=T0 + timedelta(minutes=minute), **vals)
    return PremiumSample.objects.create(**kw) if save else PremiumSample(**kw)


def test_opens_only_when_net_edge_clears_costs():
    p = G.Params(min_edge_pct=D("0.5"))
    # 50k trade: costs 0.3% fees + 0.2% transfers = 0.5%
    assert p.cost_pct(D("50000")) == D("0.5")
    assert G.maybe_open(sample(0, 1809000), p, D("100000")) is None  # +0.5% gross → 0 net
    c = G.maybe_open(sample(0, 1836000), p, D("100000"))  # +2% gross
    assert c.direction == "sell_luno" and c.expected_edge_pct == D("1.5000")
    rev = G.maybe_open(sample(0, 1764000), p, D("100000"))  # Luno 2% cheaper
    assert rev.direction == "sell_binance"
    assert G.maybe_open(sample(0, 1836000), G.Params(direction="sell_binance"),
                        D("100000")) is None


def test_transit_delay_and_price_drift():
    p = G.Params(transfer_minutes=30)
    samples = [sample(0, 1836000), sample(5, 1836000), sample(30, 1800000),  # gap closed
               sample(35, 1800000)]
    out = G.simulate(samples, p, D("100000"))
    assert out["cycles"] == 1
    r = out["recent"][0]
    # Gap vanished while coins were in transit: loses fees + transfer costs.
    assert D(r["pnl_zar"]) < 0 and D(r["expected_edge_pct"]) > 1
    held = G.simulate([sample(0, 1836000), sample(30, 1836000)], p, D("100000"))
    assert D(held["pnl_zar"]) > 0  # gap still there on arrival


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="g@example.co.za", password="SecurePass1234!")


def test_live_step_and_api(alice):
    c = APIClient()
    c.force_authenticate(alice)
    r = c.post("/api/v1/premium/gap/bots/", {"asset": "BTC", "trade_size_zar": "50000",
                                             "transfer_minutes": 10}, format="json")
    assert r.status_code == 201
    bot = GapBot.objects.get()
    G.step_bots(sample(0, 1836000))
    cyc = GapCycle.objects.get(bot=bot)
    bot.refresh_from_db()
    assert cyc.status == "in_transit" and bot.balance_zar == D("50000")
    G.step_bots(sample(5, 1836000))  # not arrived yet
    assert GapCycle.objects.filter(status="in_transit").count() == 1
    G.step_bots(sample(10, 1836000))  # arrives, closes, may reopen
    cyc.refresh_from_db()
    assert cyc.status == "closed" and cyc.pnl_zar > 0
    out = c.get("/api/v1/premium/gap/bots/").data[0]
    assert out["cycles"] == 1 and D(out["pnl_zar"]) > 0
    assert c.patch(f"/api/v1/premium/gap/bots/{bot.id}/", {"fee_pct": "9"},
                   format="json").status_code == 400
    assert c.patch(f"/api/v1/premium/gap/bots/{bot.id}/", {"active": False},
                   format="json").data["active"] is False
    other = User.objects.create_user(email="o@example.co.za", password="SecurePass1234!")
    o = APIClient()
    o.force_authenticate(other)
    assert o.delete(f"/api/v1/premium/gap/bots/{bot.id}/").status_code == 404


def test_simulate_endpoint(alice):
    for m, price in [(0, 1836000), (30, 1836000), (60, 1809000), (90, 1850000),
                     (120, 1850000)]:
        sample(m, price, save=True)
    c = APIClient()
    c.force_authenticate(alice)
    r = c.post("/api/v1/premium/gap/simulate/", {"asset": "BTC", "days": 3,
                                                "transfer_minutes": 30}, format="json")
    assert r.status_code == 200 and r.data["samples"] == 5 and r.data["cycles"] >= 1
    assert r.data["mode"] == "SIMULATED"
    assert c.post("/api/v1/premium/gap/simulate/", {"direction": "sideways"},
                  format="json").status_code == 400
