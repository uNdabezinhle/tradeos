"""SARS tax report: tax years, FIFO, derivatives, views, CSV."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from bots.models import Bot, Trade
from tax.report import build, tax_year_bounds, tax_year_of, to_csv

User = get_user_model()
D = Decimal
TZ = timezone.get_current_timezone()


def at(y, m, d):
    return timezone.make_aware(datetime(y, m, d, 12), TZ)


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="tax@example.co.za", password="SecurePass1234!")


def bot(owner, venue="binance", name="Spot"):
    return Bot.objects.create(owner=owner, name=name, venue=venue, symbol="BTC/USDT",
                              interval="1h", strategy_key="sma_crossover",
                              strategy_params={"fast_period": 5, "slow_period": 20},
                              execution_mode="live")


def fill(b, side, qty, price, when, fx="18", fee="0", n=[0], mode="live"):  # noqa: B006
    n[0] += 1
    return Trade.objects.create(bot=b, symbol=b.symbol, side=side, quantity=D(qty),
                                price=D(price), fee=D(fee), fee_asset="USDT",
                                client_order_id=f"t{n[0]}", signal_reason="x",
                                execution_mode=mode, executed_at=when,
                                fx_zar=D(fx) if fx else None)


def test_tax_year_boundaries():
    assert tax_year_of(at(2026, 2, 28)) == 2026
    assert tax_year_of(at(2026, 3, 1)) == 2027
    s, e = tax_year_bounds(2027)
    assert s.date().isoformat() == "2026-03-01" and e.date().isoformat() == "2027-03-01"


def test_fifo_across_bots_and_years(alice):
    a, b = bot(alice, name="A"), bot(alice, name="B")
    fill(a, "buy", "1", "1000", at(2026, 1, 10), fx="18")          # lot 1 (prior year)
    fill(b, "buy", "1", "2000", at(2026, 4, 1), fx="18", fee="2")  # lot 2
    fill(a, "sell", "1.5", "3000", at(2026, 6, 1), fx="19", fee="4.5")
    r = build(alice, 2027)
    d = r["lines"]["disposals"][0]
    # proceeds (4500-4.5)*19 ; cost 1*1000*18 + 0.5*(2002*18)
    assert d["proceeds_zar"] == D("85414.5")
    assert d["base_cost_zar"] == D("18000") + D("0.5") * D("2002") * 18
    assert d["acquired"] == "2026-01-10…2026-04-01"
    assert r["spot"]["net_gain"] == "49396.50"
    cap = r["views"]["capital"]
    assert cap["annual_exclusion"] == "50000.00" and cap["taxable_amount"] == "0.00"
    # Prior year had no disposals
    assert build(alice, 2026)["spot"]["disposals"] == 0


def test_capital_view_inclusion_and_loss(alice):
    a = bot(alice)
    fill(a, "buy", "1", "10000", at(2026, 4, 1), fx="18")
    fill(a, "sell", "1", "20000", at(2026, 5, 1), fx="18")  # gain R180 000
    cap = build(alice, 2027)["views"]["capital"]
    assert cap["after_exclusion"] == "130000.00" and cap["taxable_amount"] == "52000.00"
    b = bot(alice, name="L")
    b.symbol = "ETH/USDT"
    b.save()
    fill(b, "buy", "1", "10000", at(2026, 4, 2), fx="18")
    fill(b, "sell", "1", "500", at(2026, 5, 2), fx="18")  # loss R171 000
    r = build(alice, 2027)
    assert r["spot"]["net_gain"] == "9000.00"
    assert r["views"]["capital"]["taxable_amount"] == "0.00"


def test_derivatives_and_unmatched_and_estimated(alice):
    fut = bot(alice, venue="binance_futures", name="Fut")
    fill(fut, "sell", "1", "100", at(2026, 4, 1), fx="18")   # open short
    fill(fut, "buy", "1", "90", at(2026, 4, 2), fx="18")     # cover +10
    spot = bot(alice)
    fill(spot, "sell", "1", "100", at(2026, 4, 3), fx="18")  # no recorded purchase
    fill(spot, "sell", "1", "100", at(2026, 4, 4), fx=None)  # no rate at all
    r = build(alice, 2027)
    assert r["derivatives"]["net_result"] == "180.00"
    assert any("no recorded purchase" in w for w in r["warnings"])
    # No rate at fill and no live rate in tests: line left out with a warning.
    assert any("No rand rate" in w for w in r["warnings"])


def test_demo_trades_excluded_by_default(alice):
    a = bot(alice)
    fill(a, "buy", "1", "100", at(2026, 4, 1), mode="shadow")
    fill(a, "sell", "1", "200", at(2026, 4, 2), mode="shadow")
    assert build(alice, 2027)["spot"]["disposals"] == 0
    assert build(alice, 2027, mode="shadow")["spot"]["disposals"] == 1


def test_api_and_csv(alice):
    a = bot(alice)
    fill(a, "buy", "1", "100", at(2026, 4, 1))
    fill(a, "sell", "1", "150", at(2026, 4, 2))
    c = APIClient()
    c.force_authenticate(alice)
    r = c.get("/api/v1/tax/report/?year=2027")
    assert r.status_code == 200 and r.data["spot"]["net_gain"] == "900.00"
    assert "Not tax advice" in r.data["disclaimer"]
    r = c.get("/api/v1/tax/report/?year=2027&export=csv")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    body = r.content.decode()
    assert "SPOT DISPOSALS (FIFO)" in body and "Spot net gain,900.00" in body
    assert c.get("/api/v1/tax/report/?year=abc").status_code == 400
    assert c.get("/api/v1/tax/report/?mode=x").status_code == 400
    assert "TRADΞOS tax report" in to_csv(build(alice, 2027))


def test_fill_records_rate_for_live_only(alice, settings, monkeypatch):
    from bots import engine
    settings.TAX_FX_LIVE = True
    monkeypatch.setattr("wallet.fx.mid_rate", lambda: D("18.5"))
    assert engine._fx_zar("BTC/USDT", "live") == D("18.5")
    assert engine._fx_zar("BTC/USDT", "shadow") is None
    assert engine._fx_zar("BTC/ZAR", "live") == D("1")
    assert engine._fx_zar("EUR/GBP", "live") is None
