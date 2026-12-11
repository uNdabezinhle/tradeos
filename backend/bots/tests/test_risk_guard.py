"""Account risk guard: daily loss, exposure, running-bot cap, kill switch."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from bots import guard as g
from bots.models import AccountRiskGuard, Bot, EquitySnapshot, Position, RiskRejection, Trade
from notifications.models import Kind, Notification

User = get_user_model()
D = Decimal


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="alice@example.co.za", password="SecurePass1234!")


def mkbot(owner, name="A", status=Bot.Status.RUNNING, **kw):
    kw.setdefault("allocation", D("1000"))
    return Bot.objects.create(owner=owner, name=name, venue="paper", symbol="BTC/USDT",
                              interval="1h", strategy_key="sma_crossover",
                              strategy_params={"fast_period": 5, "slow_period": 20},
                              stop_loss_pct=D("50"),
                              max_drawdown_pct=D("90"), status=status,
                              execution_mode=Bot.ExecutionMode.SHADOW, **kw)


def snap(bot, equity, when, mark=None):
    EquitySnapshot.objects.create(bot=bot, equity=D(equity), mark_price=mark, taken_at=when)


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def configure(user, **kw):
    guard = g.guard_for(user)
    for k, v in kw.items():
        setattr(guard, k, v)
    guard.save()
    return guard


def test_daily_loss_trips_and_blocks_until_midnight(alice):
    bot = mkbot(alice)
    snap(bot, "1000", g.day_start() - timedelta(hours=2))
    snap(bot, "960", timezone.now())
    guard = configure(alice, scope="all", daily_loss_limit_pct=D("5"))
    assert g.check_after_tick(bot.id, force=True) is None  # -4%: fine
    snap(bot, "940", timezone.now() + timedelta(seconds=1))
    out = g.check_after_tick(bot.id, force=True)
    assert out["tripped"] and "6.00%" in out["reason"]
    guard.refresh_from_db()
    assert guard.locked_until == g.next_midnight()
    assert "blocked until" in g.entry_block_reason(bot, D("100"))
    assert g.start_block_reason(alice, mkbot(alice, "B", status=Bot.Status.STOPPED))
    assert Notification.objects.filter(user=alice, kind=Kind.RISK_GUARD).count() == 1
    # Already locked: no second trip / alert.
    assert g.check_after_tick(bot.id, force=True) is None


def test_live_scope_ignores_demo_bots(alice):
    bot = mkbot(alice)
    snap(bot, "1000", g.day_start() - timedelta(hours=1))
    snap(bot, "500", timezone.now())
    configure(alice, scope="live", daily_loss_limit_usd=D("10"))
    assert g.check_after_tick(bot.id, force=True) is None
    assert g.entry_block_reason(bot, D("100")) is None


def test_flatten_on_trip_closes_positions(alice):
    bot = mkbot(alice)
    Position.objects.update_or_create(bot=bot, symbol=bot.symbol,
                                      defaults={"quantity": D("0.01"),
                                                "average_entry": D("50000")})
    snap(bot, "1000", g.day_start() - timedelta(hours=1))
    snap(bot, "800", timezone.now())
    configure(alice, scope="all", daily_loss_limit_usd=D("100"), on_trip="flatten")
    out = g.check_after_tick(bot.id, force=True)
    assert out["flattened"] == [str(bot.id)]
    bot.refresh_from_db()
    assert bot.status == Bot.Status.STOPPED
    assert Position.objects.get(bot=bot).quantity == 0
    t = Trade.objects.filter(bot=bot).latest("executed_at")
    assert t.signal_reason.startswith("Account risk guard")


def test_exposure_cap(alice):
    a, b = mkbot(alice, "A"), mkbot(alice, "B")
    Position.objects.update_or_create(bot=a, symbol=a.symbol,
                                      defaults={"quantity": D("0.01"),
                                                "average_entry": D("50000")})
    snap(a, "1000", timezone.now(), mark=D("60000"))  # 600 notional at mark
    configure(alice, scope="all", max_exposure_usd=D("1000"))
    assert g.exposure(g.guard_for(alice)) == D("600")
    assert g.entry_block_reason(b, D("300")) is None
    assert "over the 1000" in g.entry_block_reason(b, D("500"))


def test_running_bot_cap(alice):
    mkbot(alice, "A")
    b = mkbot(alice, "B", status=Bot.Status.STOPPED)
    configure(alice, scope="all", max_running_bots=1)
    r = api(alice).post(f"/api/v1/bots/{b.id}/start/")
    assert r.status_code == 403 and r.data["code"] == "risk_guard"


def test_kill_switch_is_per_user_and_blocks_until_release(alice, settings):
    bob = User.objects.create_user(email="bob@example.co.za", password="SecurePass1234!")
    mine, theirs = mkbot(alice, "A"), mkbot(bob, "B")
    r = api(alice).post("/api/v1/ops/kill-switch/", {}, format="json")
    assert r.status_code == 200 and r.data["stopped"] == 1 and r.data["beat_paused"] is False
    assert cache.get("global_beat_paused") is None
    theirs.refresh_from_db()
    assert theirs.status == Bot.Status.RUNNING  # other users untouched
    r = api(alice).post(f"/api/v1/bots/{mine.id}/start/")
    assert r.status_code == 403 and "kill switch" in r.data["detail"].lower()
    assert "kill switch" in g.entry_block_reason(mine, D("1"))
    # Regular users can no longer resume global dispatch.
    assert api(alice).post("/api/v1/ops/beat/resume/", {"force": True},
                           format="json").status_code == 403
    r = api(alice).post("/api/v1/risk-guard/release/")
    assert r.data["kill_switch"] is False and not r.data["locked"]
    assert g.start_block_reason(alice, mine) is None


class _AlwaysBuy:
    supports_short = False

    def evaluate(self, candles, params):
        from bots.risk import Intent, Signal
        return Signal(Intent.ENTER_LONG, reason="test entry")


def test_engine_refuses_entry_while_guarded(alice, monkeypatch):
    from bots import engine
    from wallet.services import allocate_to_bot, seed_cash
    monkeypatch.setattr(engine, "get_strategy", lambda key: _AlwaysBuy())
    seed_cash(alice, D("10000"), reference="seed")
    bot = mkbot(alice, allocation=D("0"))
    allocate_to_bot(alice, bot, D("5000"))
    configure(alice, scope="all", kill_switch=True)
    out = engine.run_tick_sync(bot.id)
    assert "kill switch" in out["guard"]
    assert not Trade.objects.filter(bot=bot).exists()
    assert RiskRejection.objects.filter(bot=bot, reason__startswith="Account risk guard").exists()
    configure(alice, kill_switch=False)
    engine.run_tick_sync(bot.id)
    assert Trade.objects.filter(bot=bot, side="buy").exists()


def test_patch_validation_and_status(alice):
    c = api(alice)
    r = c.patch("/api/v1/risk-guard/", {"daily_loss_limit_pct": "3", "scope": "all",
                                        "max_running_bots": 4, "on_trip": "flatten"},
                format="json")
    assert r.status_code == 200 and r.data["daily_loss_limit_pct"] == "3.00"
    assert r.data["today"]["pnl"] == "0.00" and r.data["on_trip"] == "flatten"
    for bad in ({"daily_loss_limit_pct": "150"}, {"scope": "x"}, {"max_running_bots": 0},
                {"max_exposure_usd": "-1"}, {"on_trip": "panic"}):
        assert c.patch("/api/v1/risk-guard/", bad, format="json").status_code == 400
    r = c.patch("/api/v1/risk-guard/", {"daily_loss_limit_pct": None}, format="json")
    assert r.data["daily_loss_limit_pct"] is None
    assert AccountRiskGuard.objects.get(user=alice).scope == "all"
