"""News pause around scheduled high-impact events."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from bots import engine
from bots.models import Bot, RiskRejection, Trade
from bots.tests.test_smart_exits import AlwaysBuy
from markets.events import entry_block_reason
from markets.models import EconomicEvent

User = get_user_model()
D = Decimal


@pytest.fixture(autouse=True)
def _cache():
    cache.clear()
    yield
    cache.clear()


def test_seeded_dates(db):
    fomc = EconomicEvent.objects.filter(title__startswith="US Federal Reserve")
    sarb = EconomicEvent.objects.filter(title="SARB MPC rate decision")
    assert sarb.count() == 6 and fomc.count() == 9
    jan = fomc.get(at__date="2027-01-27")
    # 2 p.m. New York in January = 19:00 UTC = 21:00 SAST
    assert jan.at.astimezone(ZoneInfo("UTC")).hour == 19
    assert sarb.filter(at__date="2027-09-29").exists()
    # The Oct 2027 FOMC strategy meeting has no rate decision.
    assert not fomc.filter(at__year=2027, at__month=10).exists()


@pytest.fixture
def bot(db, monkeypatch):
    u = User.objects.create_user(email="n@example.co.za", password="SecurePass1234!")
    b = Bot.objects.create(owner=u, name="N", venue="paper", symbol="BTC/USDT", interval="1h",
                           strategy_key="sma_crossover",
                           strategy_params={"fast_period": 5, "slow_period": 20},
                           allocation=D("1000"), max_position_pct=D("50"),
                           stop_loss_pct=D("20"), max_drawdown_pct=D("90"),
                           status=Bot.Status.RUNNING, news_pause_minutes=30,
                           news_pause_regions=["ZA"])
    return b


def test_window_and_regions(bot):
    assert entry_block_reason(bot) is None
    EconomicEvent.objects.create(title="US CPI", region="US", at=timezone.now()
                                 + timedelta(minutes=10))
    assert entry_block_reason(bot) is None  # bot only pauses for ZA
    cache.clear()
    EconomicEvent.objects.create(title="SA CPI", region="ZA", at=timezone.now()
                                 - timedelta(minutes=20))
    msg = entry_block_reason(bot)
    assert msg.startswith("News pause: SA CPI")
    cache.clear()
    bot.news_pause_regions = []
    bot.news_pause_minutes = None
    assert entry_block_reason(bot) is None


def test_engine_blocks_entries_not_exits(bot, monkeypatch):
    from bots.tests.test_grid import FakeAdapter
    fake = FakeAdapter()
    monkeypatch.setattr(engine, "_build_adapter_for_bot", lambda b: fake)
    monkeypatch.setattr(engine, "get_strategy", lambda k: AlwaysBuy())
    AlwaysBuy.fire = True
    EconomicEvent.objects.create(title="SARB surprise", region="ZA",
                                 at=timezone.now() + timedelta(minutes=5))
    fake.ts += 3600
    out = engine.run_tick_sync(bot.id)
    assert out["guard"].startswith("News pause")
    assert not Trade.objects.filter(bot=bot).exists()
    assert RiskRejection.objects.filter(bot=bot, reason__startswith="News pause").exists()
    AlwaysBuy.fire = False


def test_api(bot):
    staff = User.objects.create_user(email="s@example.co.za", password="SecurePass1234!",
                                     is_staff=True)
    c = APIClient()
    c.force_authenticate(staff)
    at = (timezone.now() + timedelta(days=2)).isoformat()
    assert c.post("/api/v1/watchlist/events/", {"title": "US jobs report", "region": "US",
                                               "at": at}, format="json").status_code == 201
    u = APIClient()
    u.force_authenticate(bot.owner)
    assert u.post("/api/v1/watchlist/events/", {"title": "x", "region": "US", "at": at},
                  format="json").status_code == 403
    rows = u.get("/api/v1/watchlist/events/?days=60&regions=US").data
    assert any(r["title"] == "US jobs report" for r in rows)
    assert all(r["region"] in ("US", "GLOBAL") for r in rows)
    Bot.objects.filter(pk=bot.pk).update(status=Bot.Status.PAUSED)  # running bots are locked
    r = u.patch(f"/api/v1/bots/{bot.id}/", {"news_pause_minutes": 2}, format="json")
    assert r.status_code == 400 and "news_pause_minutes" in r.data
    r = u.patch(f"/api/v1/bots/{bot.id}/", {"news_pause_regions": ["EU"]}, format="json")
    assert r.status_code == 400 and "news_pause_regions" in r.data
    r = u.patch(f"/api/v1/bots/{bot.id}/", {"news_pause_minutes": 60,
                                           "news_pause_regions": ["US", "ZA"]}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["news_pause_minutes"] == 60


def test_local_time_in_message(bot):
    when = datetime(2030, 1, 1, 13, 0, tzinfo=ZoneInfo("UTC"))
    EconomicEvent.objects.create(title="Test", region="ZA", at=when)
    from unittest.mock import patch
    with patch("markets.events.timezone.now", return_value=when):
        assert "01 Jan 15:00" in entry_block_reason(bot)  # SAST
