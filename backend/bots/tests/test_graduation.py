"""Demo-first lifecycle: graduation checks, promotion and live probation."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from bots.graduation import check_live_probation, evaluate
from bots.models import Bot, EquitySnapshot, Trade

User = get_user_model()
D = Decimal


@pytest.fixture
def user(db):
    return User.objects.create_user(email="grad@example.co.za", password="SecurePass1234!")


@pytest.fixture
def client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def make_bot(user, **kw):
    defaults = dict(
        owner=user, name="g", venue="binance", symbol="BTC/USDT", interval="1h",
        strategy_key="sma_crossover", strategy_params={"fast_period": 5, "slow_period": 20},
        allocation=D("1000"), execution_mode=Bot.ExecutionMode.SHADOW,
        status=Bot.Status.PAUSED,
    )
    defaults.update(kw)
    bot = Bot.objects.create(**defaults)
    return bot


def record(bot, days: int, trips: list[Decimal], equities: list[Decimal], marks=None):
    """Write round trips (buy 1 @100, sell @100+pnl) and equity snapshots."""
    start = timezone.now() - timedelta(days=days)
    bot.demo_since = start
    bot.save(update_fields=["demo_since"])
    t = start
    for i, pnl in enumerate(trips):
        for side, price in (("buy", D("100")), ("sell", D("100") + pnl)):
            t += timedelta(minutes=30)
            Trade.objects.create(
                bot=bot, symbol=bot.symbol, side=side, quantity=D("1"), price=price,
                fee=D("0"), client_order_id=f"{bot.id}-{i}-{side}", signal_reason="t",
                execution_mode="shadow", executed_at=t,
            )
    marks = marks or [D("100")] * len(equities)
    step = timedelta(days=days) / max(len(equities), 1)
    for i, (e, mk) in enumerate(zip(equities, marks, strict=True)):
        EquitySnapshot.objects.create(bot=bot, equity=e, mark_price=mk, taken_at=start + step * i)


def test_fresh_bot_is_not_eligible(user):
    report = evaluate(make_bot(user))
    assert report["eligible"] is False
    assert report["passed"] < report["total"]


def test_good_record_is_eligible(user):
    bot = make_bot(user)
    trips = [D("3")] * 18 + [D("-2")] * 4  # PF 54/8 = 6.75
    record(bot, 20, trips, [D("1000"), D("1020"), D("1010"), D("1060")],
           marks=[D("100"), D("101"), D("100"), D("102")])
    report = evaluate(bot)
    assert report["eligible"], report["checks"]


@pytest.mark.parametrize(
    "days,trips,equities,marks,failing",
    [
        (5, [D("3")] * 25, [D("1000"), D("1100")], None, "demo_days"),
        (20, [D("3")] * 5, [D("1000"), D("1100")], None, "closed_trades"),
        (20, [D("1"), D("-1")] * 12, [D("1000"), D("1000")], None, "net_return"),
        (20, [D("2"), D("-2")] * 11 + [D("1")] * 2, [D("1000"), D("1010")], None, "profit_factor"),
        (20, [D("3")] * 25, [D("1000"), D("1200"), D("1000"), D("1210")], None, "max_drawdown"),
        (20, [D("3")] * 25, [D("1000"), D("1050")], [D("100"), D("120")], "beat_buy_and_hold"),
    ],
)
def test_each_check_can_block(user, days, trips, equities, marks, failing):
    bot = make_bot(user)
    record(bot, days, trips, equities, marks=marks)
    checks = {c["key"]: c["passed"] for c in evaluate(bot)["checks"]}
    assert checks[failing] is False
    assert not evaluate(bot)["eligible"]


def test_live_bot_creation_blocked(client):
    resp = client.post("/api/v1/bots/", {
        "name": "x", "venue": "binance", "symbol": "BTC/USDT", "strategy_key": "sma_crossover",
        "strategy_params": {"fast_period": 5, "slow_period": 20},
        "execution_mode": "live", "acknowledge_live_risk": True,
    }, format="json")
    assert resp.status_code == 400


def test_created_bot_starts_demo_clock(client):
    resp = client.post("/api/v1/bots/", {
        "name": "x", "venue": "paper", "symbol": "SOL/USDT", "strategy_key": "sma_crossover",
        "strategy_params": {"fast_period": 5, "slow_period": 20},
    }, format="json")
    assert resp.status_code == 201
    assert resp.data["execution_mode"] == "shadow"
    assert resp.data["demo_since"]


def test_patch_to_live_blocked(client, user):
    bot = make_bot(user)
    resp = client.patch(f"/api/v1/bots/{bot.id}/",
                        {"execution_mode": "live", "acknowledge_live_risk": True}, format="json")
    assert resp.status_code == 400


def test_promote_requires_eligibility_and_gates(client, user, settings):
    bot = make_bot(user)
    assert client.post(f"/api/v1/bots/{bot.id}/promote/", {}, format="json").status_code == 400
    r = client.post(f"/api/v1/bots/{bot.id}/promote/", {"acknowledge_live_risk": True},
                    format="json")
    assert r.status_code == 409 and r.data["code"] == "not_eligible"

    record(bot, 20, [D("3")] * 18 + [D("-2")] * 4, [D("1000"), D("1060")],
           marks=[D("100"), D("101")])
    settings.LIVE_TRADING_ENABLED = False
    g = client.get(f"/api/v1/bots/{bot.id}/graduation/").data
    assert g["eligible"] and not g["can_promote"]
    assert any("switched off" in b for b in g["blockers"])
    r = client.post(f"/api/v1/bots/{bot.id}/promote/", {"acknowledge_live_risk": True},
                    format="json")
    assert r.status_code == 403
    bot.refresh_from_db()
    assert bot.execution_mode == Bot.ExecutionMode.SHADOW


def test_promote_succeeds_when_everything_passes(client, user, settings):
    bot = make_bot(user)
    record(bot, 20, [D("3")] * 18 + [D("-2")] * 4, [D("1000"), D("1060")],
           marks=[D("100"), D("101")])
    settings.LIVE_TRADING_ENABLED = True
    with patch("bots.live_gates.assert_live_bot_ready", return_value=None):
        r = client.post(f"/api/v1/bots/{bot.id}/promote/", {"acknowledge_live_risk": True},
                        format="json")
    assert r.status_code == 200, r.data
    bot.refresh_from_db()
    assert bot.execution_mode == Bot.ExecutionMode.LIVE
    assert bot.status == Bot.Status.PAUSED  # user starts it deliberately
    assert bot.graduated_at is not None


def test_probation_breach_liquidates_and_demotes(user):
    bot = make_bot(user, execution_mode=Bot.ExecutionMode.LIVE, status=Bot.Status.RUNNING)
    bot.graduated_at = timezone.now() - timedelta(days=2)
    bot.save(update_fields=["graduated_at"])
    for i, e in enumerate([D("1000"), D("1040"), D("980")]):  # 5.8% off the peak
        EquitySnapshot.objects.create(bot=bot, equity=e, taken_at=timezone.now() - timedelta(hours=10 - i))
    with patch("bots.engine.liquidate_bot_sync", return_value={"ok": True}) as liq:
        out = check_live_probation(bot.id)
    liq.assert_called_once()
    bot.refresh_from_db()
    assert out["demoted"] is True
    assert bot.execution_mode == Bot.ExecutionMode.SHADOW
    assert bot.status == Bot.Status.PAUSED
    assert "probation" in bot.demotion_reason


def test_probation_within_limit_does_nothing(user):
    bot = make_bot(user, execution_mode=Bot.ExecutionMode.LIVE, status=Bot.Status.RUNNING)
    bot.graduated_at = timezone.now() - timedelta(days=2)
    bot.save(update_fields=["graduated_at"])
    for i, e in enumerate([D("1000"), D("1040"), D("1010")]):  # 2.9%
        EquitySnapshot.objects.create(bot=bot, equity=e, taken_at=timezone.now() - timedelta(hours=10 - i))
    with patch("bots.engine.liquidate_bot_sync") as liq:
        assert check_live_probation(bot.id) is None
    liq.assert_not_called()


def test_probation_liquidation_failure_stops_bot_in_live(user):
    bot = make_bot(user, execution_mode=Bot.ExecutionMode.LIVE, status=Bot.Status.RUNNING)
    bot.graduated_at = timezone.now() - timedelta(days=1)
    bot.save(update_fields=["graduated_at"])
    for i, e in enumerate([D("1000"), D("900")]):
        EquitySnapshot.objects.create(bot=bot, equity=e, taken_at=timezone.now() - timedelta(hours=5 - i))
    with patch("bots.engine.liquidate_bot_sync", return_value={"ok": False, "error": "venue down"}):
        out = check_live_probation(bot.id)
    bot.refresh_from_db()
    assert out["demoted"] is False
    assert bot.execution_mode == Bot.ExecutionMode.LIVE
    assert bot.status == Bot.Status.ERROR


def test_demote_endpoint(client, user):
    bot = make_bot(user, execution_mode=Bot.ExecutionMode.LIVE)
    r = client.post(f"/api/v1/bots/{bot.id}/demote/")
    assert r.status_code == 200
    bot.refresh_from_db()
    assert bot.execution_mode == Bot.ExecutionMode.SHADOW and bot.demo_since
