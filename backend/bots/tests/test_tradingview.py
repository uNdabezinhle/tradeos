"""TradingView webhooks: URL issuing, parsing, execution, safety checks."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots import engine
from bots.models import Bot, Position, RiskRejection, Trade, WebhookEndpoint, WebhookSignal
from bots.tests.test_grid import FakeAdapter
from bots.webhooks import WebhookError, parse

User = get_user_model()
D = Decimal


@pytest.fixture
def setup(db, monkeypatch, settings):
    settings.DEBUG = True
    u = User.objects.create_user(email="tv@example.co.za", password="SecurePass1234!")
    bot = Bot.objects.create(owner=u, name="TV", venue="paper", symbol="BTC/USDT",
                             interval="1h", strategy_key="tradingview", strategy_params={},
                             allocation=D("1000"), max_position_pct=D("50"),
                             stop_loss_pct=D("20"), max_drawdown_pct=D("90"),
                             status=Bot.Status.RUNNING, allow_short=True)
    fake = FakeAdapter()
    monkeypatch.setattr(engine, "_build_adapter_for_bot", lambda b: fake)
    c = APIClient()
    c.force_authenticate(u)
    r = c.post(f"/api/v1/bots/{bot.id}/webhook/")
    assert r.status_code == 201
    token = r.data["url"].rstrip("/").rsplit("/", 1)[-1]
    return u, bot, fake, c, token


def hook(token, body, ctype="application/json"):
    data = json.dumps(body) if isinstance(body, dict) else body
    return APIClient().post(f"/api/v1/hooks/tradingview/{token}/", data=data,
                            content_type=ctype)


def qty(bot):
    return Position.objects.get(bot=bot).quantity


def test_parse():
    assert parse(b"buy", "text/plain")["action"] == "buy"
    assert parse(b'{"action": "SELL", "size_pct": 25}', "")["size_pct"] == 25
    with pytest.raises(WebhookError):
        parse(b"moon", "text/plain")


def test_token_stored_hashed_and_rotates(setup):
    u, bot, fake, c, token = setup
    ep = WebhookEndpoint.objects.get(bot=bot)
    assert token not in ep.token_hash and ep.token_hint == token[-6:]
    status = c.get(f"/api/v1/bots/{bot.id}/webhook/").data
    assert status["enabled"] and "url" not in status
    new = c.post(f"/api/v1/bots/{bot.id}/webhook/").data["url"].rstrip("/").rsplit("/", 1)[-1]
    assert hook(token, "buy", "text/plain").status_code == 404  # old URL is dead
    assert hook(new, "buy", "text/plain").status_code == 200


def test_buy_size_sell_and_flip(setup):
    u, bot, fake, c, token = setup
    r = hook(token, {"action": "buy", "size_pct": 50, "comment": "breakout"})
    assert r.status_code == 200 and r.data["status"] == "executed", r.data
    assert qty(bot) == D("2.5")  # 50% of the 500 cap at price 100
    assert "TradingView alert: buy (breakout)" in Trade.objects.get(bot=bot).signal_reason
    assert hook(token, {"action": "short"}).data["status"] == "executed"  # flip
    assert qty(bot) < 0
    assert Trade.objects.filter(bot=bot).count() == 3
    assert hook(token, {"action": "buy"}).data["status"] == "executed"  # cover + long
    assert qty(bot) > 0
    assert hook(token, "exit", "text/plain").data["status"] == "executed"
    assert qty(bot) == 0
    assert hook(token, "close", "text/plain").data["status"] == "ignored"


def test_short_needs_shorts_enabled(setup):
    u, bot, fake, c, token = setup
    Bot.objects.filter(pk=bot.pk).update(allow_short=False)
    r = hook(token, {"action": "short"})
    assert r.data["status"] == "ignored" and "shorts enabled" in r.data["detail"]
    assert hook(token, {"action": "sell"}).data["detail"] == "Nothing to sell."


def test_duplicates_throttle_and_stopped_bot(setup, monkeypatch):
    u, bot, fake, c, token = setup
    assert hook(token, {"action": "buy", "id": "a1"}).status_code == 200
    assert hook(token, {"action": "buy", "id": "a1"}).status_code == 409
    Bot.objects.filter(pk=bot.pk).update(status=Bot.Status.PAUSED)
    assert hook(token, {"action": "exit"}).data["status"] == "ignored"
    import bots.webhooks as W
    monkeypatch.setattr(W, "MAX_PER_HOUR", 2)
    assert hook(token, {"action": "exit"}).status_code == 429


def test_guard_and_risk_limits_apply(setup):
    from bots.guard import guard_for
    u, bot, fake, c, token = setup
    g = guard_for(u)
    g.scope, g.kill_switch = "all", True
    g.save()
    r = hook(token, {"action": "buy"})
    assert r.data["status"] == "rejected" and "kill switch" in r.data["detail"]
    assert RiskRejection.objects.filter(bot=bot).exists()
    assert WebhookSignal.objects.get(bot=bot).status == "rejected"


def test_disable_and_wrong_strategy(setup):
    u, bot, fake, c, token = setup
    assert c.delete(f"/api/v1/bots/{bot.id}/webhook/").status_code == 204
    assert hook(token, "buy", "text/plain").status_code == 404
    other = Bot.objects.create(owner=u, name="SMA", venue="paper", symbol="BTC/USDT",
                               interval="1h", strategy_key="sma_crossover",
                               strategy_params={"fast_period": 5, "slow_period": 20})
    r = c.post(f"/api/v1/bots/{other.id}/webhook/")
    assert r.status_code == 400 and r.data["code"] == "wrong_strategy"
    stranger = User.objects.create_user(email="x@example.co.za", password="SecurePass1234!")
    s = APIClient()
    s.force_authenticate(stranger)
    assert s.post(f"/api/v1/bots/{bot.id}/webhook/").status_code == 404


def test_ticks_still_enforce_stop_loss(setup):
    u, bot, fake, c, token = setup
    hook(token, {"action": "buy"})
    fake.mark = D("70")
    fake.ts += 3600
    engine.run_tick_sync(bot.id)
    assert qty(bot) == 0
