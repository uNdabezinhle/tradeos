"""Marketplace: publish, browse, copy, private strategies, commissions."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from bots.engine import _apply_fill, _position_for
from bots.graduation import promote
from bots.models import Bot, EquitySnapshot, Trade
from brokers.base import OrderResult, OrderSide
from marketplace.models import CommissionCharge
from marketplace.services import redact_reason
from wallet.services import seed_cash

User = get_user_model()
D = Decimal


def user(email, tier="trader", name=""):
    from billing.models import get_or_create_subscription

    u = User.objects.create_user(email=email, password="SecurePass1234!", full_name=name)
    sub = get_or_create_subscription(u)
    sub.tier = tier
    sub.save()
    return u


def client_for(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def seasoned_bot(owner, days=10, trips=12):
    bot = Bot.objects.create(
        owner=owner, name="Alpha", venue="binance_futures", symbol="BTC/USDT", interval="1h",
        strategy_key="sma_crossover", strategy_params={"fast_period": 7, "slow_period": 33},
        allocation=D("1000"), stop_loss_pct=D("3"), allow_short=True,
        execution_mode=Bot.ExecutionMode.SHADOW,
    )
    t0 = timezone.now() - timedelta(days=days)
    for i in range(trips):
        for j, (side, price) in enumerate([("buy", "100"), ("sell", "104")]):
            Trade.objects.create(bot=bot, symbol="BTC/USDT", side=side, quantity=D("1"),
                                 price=D(price), fee=D("0"), client_order_id=f"{bot.id}-{i}-{j}",
                                 signal_reason="Fast SMA(7) crossed above slow SMA(33)",
                                 execution_mode="shadow",
                                 executed_at=t0 + timedelta(hours=i * 3 + j))
    EquitySnapshot.objects.create(bot=bot, equity=D("1000"), taken_at=t0)
    EquitySnapshot.objects.create(bot=bot, equity=D("1048"), taken_at=timezone.now())
    return bot


@pytest.fixture
def creator(db):
    return user("creator@example.co.za", name="Ndaba Hlongwane")


@pytest.fixture
def buyer(db):
    u = user("buyer@example.co.za")
    seed_cash(u, D("5000"), reference="seed-buyer")
    return u


def publish(c, bot, **kw):
    body = {"bot_id": str(bot.id), "title": "BTC trend pro", "description": "Trend bot",
            "commission_pct": "20", **kw}
    return c.post("/api/v1/marketplace/listings/", body, format="json")


@pytest.mark.django_db
def test_publish_shows_verified_record_and_hides_email(creator):
    bot = seasoned_bot(creator)
    r = publish(client_for(creator), bot)
    assert r.status_code == 201, r.data
    tr = r.data["track_record"]
    assert tr["closed_trades"] == 12 and tr["record_type"] == "demo"
    assert tr["total_return_pct"] == "4.80"
    assert r.data["creator"] == "Ndaba" and "@" not in str(r.data)


@pytest.mark.django_db
@pytest.mark.parametrize("kw,code", [({"commission_pct": "60"}, "bad_commission"),
                                     ({"commission_pct": "-1"}, "bad_commission"),
                                     ({"title": "x"}, "bad_title")])
def test_publish_validation(creator, kw, code):
    r = publish(client_for(creator), seasoned_bot(creator), **kw)
    assert r.status_code == 400 and r.data["code"] == code


@pytest.mark.django_db
def test_publish_needs_history_and_ownership(creator, buyer):
    young = seasoned_bot(creator, days=2, trips=3)
    r = publish(client_for(creator), young)
    assert r.data["code"] == "not_enough_history"
    r = publish(client_for(buyer), seasoned_bot(creator))
    assert r.status_code == 404


@pytest.mark.django_db
def test_private_listing_hides_params_from_browsers_not_creator(creator, buyer):
    publish(client_for(creator), seasoned_bot(creator))
    seen_by_buyer = client_for(buyer).get("/api/v1/marketplace/listings/").data["results"][0]
    assert seen_by_buyer["bot"]["strategy_params"] is None and seen_by_buyer["bot"]["id"] is None
    seen_by_creator = client_for(creator).get("/api/v1/marketplace/listings/").data["results"][0]
    assert seen_by_creator["bot"]["strategy_params"] == {"fast_period": 7, "slow_period": 33}


@pytest.mark.django_db
def test_copy_creates_demo_bot_with_locked_rate(creator, buyer):
    lid = publish(client_for(creator), seasoned_bot(creator)).data["id"]
    bc = client_for(buyer)
    r = bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {"allocation": "1000"}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["execution_mode"] == "shadow" and r.data["commission_pct"] == "20.00"
    assert r.data["strategy_hidden"] is True and r.data["strategy_params"] is None
    assert r.data["source_listing_title"] == "BTC trend pro"
    copy = Bot.objects.get(id=r.data["id"])
    assert copy.strategy_params == {"fast_period": 7, "slow_period": 33}  # runs it though
    assert copy.allocation == D("1000")
    # creator raises the rate: existing copy keeps 20%
    client_for(creator).patch(f"/api/v1/marketplace/listings/{lid}/", {"commission_pct": "30"},
                              format="json")
    copy.refresh_from_db()
    assert copy.commission_pct == D("20")


@pytest.mark.django_db
def test_copier_cannot_change_or_duplicate_private_strategy(creator, buyer):
    lid = publish(client_for(creator), seasoned_bot(creator)).data["id"]
    bc = client_for(buyer)
    bid = bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {}, format="json").data["id"]
    r = bc.patch(f"/api/v1/bots/{bid}/", {"strategy_params": {"fast_period": 5, "slow_period": 20}},
                 format="json")
    assert r.status_code == 400
    assert bc.patch(f"/api/v1/bots/{bid}/", {"stop_loss_pct": "2"}, format="json").status_code == 200
    assert bc.post(f"/api/v1/bots/{bid}/duplicate/").status_code == 403
    r = bc.post("/api/v1/marketplace/listings/", {"bot_id": bid, "title": "resell",
                                                   "commission_pct": "5"}, format="json")
    assert r.status_code == 400


@pytest.mark.django_db
def test_own_listing_and_unlisted_cannot_be_copied(creator, buyer):
    lid = publish(client_for(creator), seasoned_bot(creator)).data["id"]
    assert client_for(creator).post(f"/api/v1/marketplace/listings/{lid}/copy/").data["code"] == "own_listing"
    client_for(creator).patch(f"/api/v1/marketplace/listings/{lid}/", {"status": "unlisted"}, format="json")
    assert client_for(buyer).post(f"/api/v1/marketplace/listings/{lid}/copy/").status_code == 404
    assert client_for(buyer).get("/api/v1/marketplace/listings/").data["results"] == []


def _fill(bot, side, qty, price, coid):
    pos = _position_for(bot)
    _apply_fill(bot, pos, OrderResult(client_order_id=coid, venue_order_id=coid, symbol=bot.symbol,
                                      side=side, quantity=D(qty), price=D(price), fee=D("0"),
                                      fee_asset="USDT", status="filled"), "t")


@pytest.mark.django_db
def test_commission_only_on_live_profit_above_high_water_mark(creator, buyer):
    lid = publish(client_for(creator), seasoned_bot(creator)).data["id"]
    bid = client_for(buyer).post(f"/api/v1/marketplace/listings/{lid}/copy/", {}, format="json").data["id"]
    bot = Bot.objects.get(id=bid)
    # demo profit: no charge
    _fill(bot, OrderSide.BUY, "1", "100", "d1")
    _fill(bot, OrderSide.SELL, "1", "150", "d2")
    assert CommissionCharge.objects.count() == 0
    promote(bot)  # hwm = demo realised (50), so demo gains are never charged
    bot.refresh_from_db()
    assert bot.commission_hwm == D("50")
    _fill(bot, OrderSide.BUY, "1", "100", "l1")
    _fill(bot, OrderSide.SELL, "1", "110", "l2")  # +10 live
    ch = CommissionCharge.objects.get()
    assert ch.profit_base == D("10") and ch.commission == D("2")
    assert ch.platform_fee == D("0.4") and ch.creator_amount == D("1.6")
    _fill(bot, OrderSide.BUY, "1", "100", "l3")
    _fill(bot, OrderSide.SELL, "1", "95", "l4")   # -5: below the mark, nothing
    _fill(bot, OrderSide.BUY, "1", "100", "l5")
    _fill(bot, OrderSide.SELL, "1", "108", "l6")  # +8 → only +3 above the old mark
    charges = list(CommissionCharge.objects.order_by("created_at"))
    assert len(charges) == 2 and charges[1].profit_base == D("3")


@pytest.mark.django_db
def test_earnings_and_my_copies(creator, buyer):
    lid = publish(client_for(creator), seasoned_bot(creator)).data["id"]
    client_for(buyer).post(f"/api/v1/marketplace/listings/{lid}/copy/", {}, format="json")
    e = client_for(creator).get("/api/v1/marketplace/earnings/").data
    assert e["listings"][0]["copies"] == 1 and e["total_accrued"] == "0.00"
    m = client_for(buyer).get("/api/v1/marketplace/my-copies/").data
    assert m["copies"][0]["commission_pct"] == "20.00" and m["copies"][0]["demo_preview"] == "0.00"


def test_redaction_strips_settings_not_prices():
    assert redact_reason("Fast SMA(7) crossed above slow SMA(33)") == \
        "Fast SMA crossed above slow SMA"
    assert redact_reason("EMA9 crossed above EMA21, RSI 61.2") == "EMA crossed above EMA, RSI 61.2"
    assert "20-bar" not in redact_reason("Close 101 broke above 20-bar high 100")
    assert "Stop-loss triggered at -3.1%" in redact_reason("Stop-loss triggered at -3.1% (limit -3%)")
