"""Demo trading competitions: joining, locks, lifecycle, standings."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from bots.models import Bot, EquitySnapshot, Trade
from competitions.models import Competition, Entry
from competitions.services import advance, standings
from competitions.tasks import advance_competitions
from notifications.models import Notification

User = get_user_model()
D = Decimal


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def staff(db):
    return User.objects.create_user(email="ops@example.co.za", password="SecurePass1234!",
                                    is_staff=True)


@pytest.fixture
def users(db):
    return [User.objects.create_user(email=f"u{i}@example.co.za", password="SecurePass1234!")
            for i in range(3)]


@pytest.fixture
def comp(staff):
    now = timezone.now()
    r = api(staff).post("/api/v1/competitions/", {
        "name": "December Sprint", "starts_at": (now + timedelta(hours=1)).isoformat(),
        "ends_at": (now + timedelta(days=7)).isoformat(), "symbols": ["BTC/USDT", "ETH/USDT"],
        "starting_balance": "10000", "min_trades": 2, "venue": "paper"}, format="json")
    assert r.status_code == 201, r.data
    return Competition.objects.get(id=r.data["id"])


def enter(u, comp, nick, **kw):
    return api(u).post(f"/api/v1/competitions/{comp.id}/join/",
                       {"nickname": nick, "preset": "trend_follower", **kw}, format="json")


def test_only_staff_create_and_validation(users, staff):
    assert api(users[0]).post("/api/v1/competitions/", {"name": "x"},
                              format="json").status_code == 403
    now = timezone.now()
    r = api(staff).post("/api/v1/competitions/", {
        "name": "Bad", "starts_at": now.isoformat(), "ends_at": now.isoformat()}, format="json")
    assert r.status_code == 400


def test_join_creates_fixed_balance_demo_bot(users, comp):
    r = enter(users[0], comp, "Satoshi", symbol="ETH/USDT")
    assert r.status_code == 201, r.data
    e = Entry.objects.get(user=users[0])
    bot = e.bot
    assert bot.allocation == D("10000") and bot.execution_mode == "shadow"
    assert bot.status == Bot.Status.PAUSED and bot.venue == "paper"
    assert bot.symbol == "ETH/USDT" and bot.strategy_key == "sma_crossover"
    assert r.data["my_entry"]["nickname"] == "Satoshi"
    assert enter(users[0], comp, "Again").data["code"] == "duplicate"
    assert enter(users[1], comp, "Satoshi").data["code"] == "duplicate"
    assert enter(users[1], comp, "Vitalik", symbol="DOGE/USDT").data["code"] == "symbol"
    assert enter(users[1], comp, "ab").data["code"] == "nickname"
    assert api(users[1]).post(f"/api/v1/competitions/{comp.id}/join/",
                              {"nickname": "TVbot", "strategy_key": "tradingview"},
                              format="json").data["code"] == "strategy"


def test_contest_bots_are_locked(users, comp):
    enter(users[0], comp, "Satoshi")
    bot = Entry.objects.get(user=users[0]).bot
    c = api(users[0])
    r = c.patch(f"/api/v1/bots/{bot.id}/", {"stop_loss_pct": "1"}, format="json")
    assert r.status_code == 400
    assert c.post(f"/api/v1/bots/{bot.id}/start/").status_code == 403  # not started yet
    r = c.post("/api/v1/marketplace/listings/", {"bot_id": str(bot.id), "title": "x",
                                                  "commission_pct": "10"}, format="json")
    assert r.status_code >= 400
    from wallet.services import LedgerError, allocate_to_bot, seed_cash
    seed_cash(users[0], D("100"), reference="s")
    with pytest.raises(LedgerError):
        allocate_to_bot(users[0], bot, D("50"))


def test_leave_only_before_start(users, comp):
    enter(users[0], comp, "Satoshi")
    bot_id = Entry.objects.get(user=users[0]).bot_id
    assert api(users[0]).post(f"/api/v1/competitions/{comp.id}/leave/").status_code == 204
    assert not Bot.objects.filter(id=bot_id).exists()
    enter(users[0], comp, "Satoshi")
    Competition.objects.filter(pk=comp.pk).update(starts_at=timezone.now() - timedelta(minutes=1))
    assert api(users[0]).post(f"/api/v1/competitions/{comp.id}/leave/").status_code == 409


def test_lifecycle_and_standings(users, comp):
    for u, nick in zip(users, ["Alpha", "Bravo", "Charlie"], strict=True):
        assert enter(u, comp, nick).status_code == 201
    start = timezone.now() - timedelta(minutes=1)
    Competition.objects.filter(pk=comp.pk).update(starts_at=start)
    out = advance_competitions()
    assert out == {str(comp.id): "active"}
    comp.refresh_from_db()
    entries = {e.nickname: e for e in comp.entries.select_related("bot")}
    assert all(e.bot.status == Bot.Status.RUNNING for e in entries.values())
    # Alpha +12%, Bravo -3%, Charlie +30% but only 1 trade (unqualified).
    for nick, eq, trades in [("Alpha", "11200", 4), ("Bravo", "9700", 2), ("Charlie", "13000", 1)]:
        b = entries[nick].bot
        when = timezone.now() - timedelta(seconds=30)
        EquitySnapshot.objects.create(bot=b, equity=D(eq), taken_at=when)
        for i in range(trades):
            Trade.objects.create(bot=b, symbol=b.symbol, side="buy", quantity=D("0.01"),
                                 price=D("100"), client_order_id=f"{nick}{i}", signal_reason="x",
                                 execution_mode="shadow", executed_at=when)
    rows = standings(comp)
    assert [(r["nickname"], r["rank"]) for r in rows] == [
        ("Alpha", 1), ("Bravo", 2), ("Charlie", None)]
    assert rows[0]["return_pct"] == "12.00" and rows[0]["strategy"] is None
    detail = api(users[1]).get(f"/api/v1/competitions/{comp.id}/").data
    assert detail["phase"] == "active" and len(detail["standings"]) == 3
    assert "email" not in str(detail["standings"])
    Competition.objects.filter(pk=comp.pk).update(ends_at=timezone.now() - timedelta(seconds=1))
    comp.refresh_from_db()
    assert advance(comp) == "finished"
    comp.refresh_from_db()
    assert comp.final_standings[0]["nickname"] == "Alpha" and comp.final_standings[0]["rank"] == 1
    assert Entry.objects.get(nickname="Alpha").final_rank == 1
    assert all(e.bot.status == Bot.Status.STOPPED for e in comp.entries.select_related("bot"))
    assert Notification.objects.filter(title="December Sprint has finished").count() == 3
    assert enter(User.objects.create_user(email="late@example.co.za", password="SecurePass1234!"),
                 comp, "Late").data["code"] == "finished"
    assert advance(comp) is None
