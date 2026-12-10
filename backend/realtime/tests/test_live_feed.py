"""Live view over the WebSocket feed: subscribe, snapshot, quotes, ticks."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from bots.models import Bot, EquitySnapshot, Trade
from realtime import consumers
from realtime.routing import websocket_urlpatterns

User = get_user_model()
APP = URLRouter(websocket_urlpatterns)


@pytest.fixture(autouse=True)
def fast_quotes(monkeypatch):
    monkeypatch.setattr(consumers, "QUOTE_INTERVAL_SECONDS", 0.05)
    from django.core.cache import cache

    cache.clear()


def _bot(owner, name="Live"):
    return Bot.objects.create(
        owner=owner, name=name, venue="paper", symbol="BTC/USDT", interval="1h",
        strategy_key="sma_crossover", strategy_params={"fast_period": 5, "slow_period": 20},
        allocation=Decimal("1000"), status=Bot.Status.RUNNING,
        last_tick_at=timezone.now() - timedelta(minutes=10),
    )


def _token(user):
    return str(RefreshToken.for_user(user).access_token)


async def _connect(token=None):
    path = "/ws/feed/" + (f"?token={token}" if token else "")
    comm = WebsocketCommunicator(APP, path)
    connected, _ = await comm.connect()
    assert connected
    hello = await comm.receive_json_from()
    assert hello["type"] == "connected"
    return comm, hello


async def _next(comm, kind, timeout=3):
    """Next frame of ``kind`` (skipping others, e.g. quotes between ticks)."""
    for _ in range(50):
        msg = await comm.receive_json_from(timeout=timeout)
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"no {kind} frame")


@pytest.mark.django_db(transaction=True)
def test_subscribe_sends_snapshot_then_streams_quotes():
    user = User.objects.create_user(email="live@example.co.za", password="x" * 12)
    bot = _bot(user)
    now = timezone.now()
    for i in range(5):
        EquitySnapshot.objects.create(bot=bot, equity=Decimal(1000 + i), cash=Decimal("1000"),
                                      mark_price=Decimal("50000"), taken_at=now - timedelta(hours=5 - i))
    Trade.objects.create(bot=bot, symbol=bot.symbol, side="buy", quantity=Decimal("0.01"),
                         price=Decimal("50000"), client_order_id="live-1", signal_reason="entry",
                         execution_mode="shadow", executed_at=now - timedelta(hours=2))

    token = _token(user)

    async def run():
        comm, hello = await _connect(token)
        assert hello["authenticated"] is True
        await comm.send_json_to({"type": "subscribe", "bot_id": str(bot.id)})
        snap = await _next(comm, "bot.snapshot")
        assert snap["bot_id"] == str(bot.id) and snap["status"] == "running"
        assert [p["equity"] for p in snap["equity"]][-1].startswith("1004")
        assert snap["trades"][0]["side"] == "buy"
        assert snap["next_tick_at"] is not None
        assert len(snap["candles"]) > 0  # paper adapter's closed synthetic bars
        q1 = await _next(comm, "market.quote")
        q2 = await _next(comm, "market.quote")
        assert q1["symbol"] == "BTC/USDT" and float(q1["mid"]) > 0
        assert q2["bot_id"] == str(bot.id)
        # Unsubscribe stops the stream
        await comm.send_json_to({"type": "unsubscribe", "bot_id": str(bot.id)})
        await comm.receive_nothing(timeout=0.3)  # drain anything already in flight
        assert await comm.receive_nothing(timeout=0.3)
        await comm.disconnect()

    async_to_sync(run)()


@pytest.mark.django_db(transaction=True)
def test_cannot_subscribe_to_someone_elses_bot():
    owner = User.objects.create_user(email="o@example.co.za", password="x" * 12)
    other = User.objects.create_user(email="x@example.co.za", password="x" * 12)
    bot = _bot(owner)
    token = _token(other)

    async def run():
        comm, _ = await _connect(token)
        await comm.send_json_to({"type": "subscribe", "bot_id": str(bot.id)})
        err = await _next(comm, "error")
        assert err["code"] == "not_found"
        await comm.send_json_to({"type": "subscribe", "bot_id": "not-a-uuid"})
        assert (await _next(comm, "error"))["code"] == "not_found"
        await comm.disconnect()

    async_to_sync(run)()


@pytest.mark.django_db(transaction=True)
def test_unauthenticated_and_subscription_limit():
    user = User.objects.create_user(email="lim@example.co.za", password="x" * 12)
    bots = [_bot(user, f"b{i}") for i in range(consumers.MAX_SUBSCRIPTIONS + 1)]
    token = _token(user)

    async def run():
        anon, hello = await _connect()
        assert hello["authenticated"] is False
        await anon.send_json_to({"type": "subscribe", "bot_id": str(bots[0].id)})
        assert (await _next(anon, "error"))["code"] == "unauthenticated"
        await anon.disconnect()

        comm, _ = await _connect(token)
        for b in bots[:-1]:
            await comm.send_json_to({"type": "subscribe", "bot_id": str(b.id)})
            await _next(comm, "bot.snapshot")
        await comm.send_json_to({"type": "subscribe", "bot_id": str(bots[-1].id)})
        assert (await _next(comm, "error"))["code"] == "too_many_subscriptions"
        await comm.disconnect()  # cancels all quote loops

    async_to_sync(run)()


@pytest.mark.django_db(transaction=True)
def test_tick_frames_reach_the_owner_with_price_and_fill():
    user = User.objects.create_user(email="tick@example.co.za", password="x" * 12)
    bot = _bot(user)
    token = _token(user)

    async def run():
        comm, _ = await _connect(token)
        await get_channel_layer().group_send(
            f"user_{user.id}",
            {"type": "bot.tick", "bot_id": str(bot.id), "ts": 1, "equity": "1010", "mark": "50100",
             "intent": "enter_long", "allowed": True, "reason": "cross",
             "fill": {"side": "buy", "price": "50110", "quantity": "0.01"}},
        )
        tick = await _next(comm, "bot.tick")
        assert tick["mark"] == "50100" and tick["fill"]["side"] == "buy"
        assert "type" in tick and tick["bot_id"] == str(bot.id)
        await comm.disconnect()

    async_to_sync(run)()


@pytest.mark.django_db(transaction=True)
def test_quote_failure_reports_error_and_keeps_connection(monkeypatch):
    user = User.objects.create_user(email="qf@example.co.za", password="x" * 12)
    bot = _bot(user)

    async def boom(venue, symbol):
        raise RuntimeError("venue down")

    monkeypatch.setattr(consumers, "fetch_quote", boom)
    token = _token(user)

    async def run():
        comm, _ = await _connect(token)
        await comm.send_json_to({"type": "subscribe", "bot_id": str(bot.id)})
        await _next(comm, "bot.snapshot")
        err = await _next(comm, "error")
        assert err["code"] == "quote_unavailable"
        await comm.send_json_to({"type": "ping"})
        assert (await _next(comm, "pong"))["type"] == "pong"
        await comm.disconnect()

    async_to_sync(run)()


@pytest.mark.django_db
def test_engine_tick_publishes_rich_frame(monkeypatch):
    """run_tick_sync's frame carries mark price, decision and timing."""
    from bots.engine import run_tick_sync

    sent = []

    class FakeLayer:
        async def group_send(self, group, message):
            sent.append((group, message))

    monkeypatch.setattr("channels.layers.get_channel_layer", lambda *a, **k: FakeLayer())
    user = User.objects.create_user(email="eng@example.co.za", password="x" * 12)
    bot = _bot(user)
    result = run_tick_sync(bot.id)
    assert result["ok"] is True
    group, frame = sent[-1]
    assert group == f"user_{user.id}"
    assert frame["type"] == "bot.tick" and frame["bot_id"] == str(bot.id)
    assert float(frame["mark"]) > 0
    assert frame["intent"] in {"hold", "enter_long", "exit_long"}
    assert "reason" in frame and "candle_ts" in frame and frame["ts"] > 0


def test_live_fetches_close_the_adapter_client(settings):
    """Each quote/candle fetch builds an adapter; its HTTP client must be released."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch

    from realtime import consumers

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    closed = []

    class FakeAdapter:
        async def get_quote(self, symbol):
            return SimpleNamespace(bid=1, ask=3, mid=2, ts=0)

        async def get_candles(self, symbol, interval, limit=200):
            return []

        async def aclose(self):
            closed.append(True)

    with patch("brokers.registry.build_adapter", return_value=FakeAdapter()):
        asyncio.run(consumers.fetch_quote("binance", "LEAK/USDT"))
        asyncio.run(consumers.fetch_candles("binance", "LEAK/USDT", "1m"))
    assert len(closed) == 2
