"""Alerts: inbox, preferences, delivery channels and model-change triggers."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from bots.models import Bot, Trade
from marketplace.tests.test_settlement import setup  # noqa: F401,F811  (fixture)
from notifications import services
from notifications.models import Kind, Notification
from notifications.services import deliver_now, handle_telegram_update, notify, prefs_for

User = get_user_model()
D = Decimal


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="alice@example.co.za", password="SecurePass1234!")


@pytest.fixture
def bot(alice):
    return Bot.objects.create(owner=alice, name="Alpha", venue="paper", symbol="BTC/USDT",
                              interval="1h", strategy_key="sma_crossover",
                              allocation=D("1000"))


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def trade(bot, reason, n="1"):
    return Trade.objects.create(bot=bot, symbol="BTC/USDT", side="sell", quantity=D("0.5"),
                                price=D("100"), fee=D("0"), client_order_id=f"{bot.id}-{n}",
                                signal_reason=reason, execution_mode="shadow",
                                executed_at=timezone.now())


def test_fill_and_risk_exit_create_inbox_rows(bot, alice, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        trade(bot, "Fast SMA crossed above slow SMA", "1")
        trade(bot, "Stop-loss triggered at -3.1% (limit -3%)", "2")
    kinds = list(Notification.objects.order_by("created_at").values_list("kind", flat=True))
    assert kinds == [Kind.FILL, Kind.RISK_EXIT]
    r = api(alice).get("/api/v1/notifications/").data
    assert r["unread"] == 2 and "SELL 0.5 BTC/USDT @ 100" in r["results"][0]["title"]


def test_bot_error_and_demotion(bot, alice):
    bot.status = Bot.Status.ERROR
    bot.last_error = "Exchange rejected the order"
    bot.save()
    bot.save()  # unchanged status: no second alert
    assert Notification.objects.filter(kind=Kind.BOT_ERROR).count() == 1
    from bots.graduation import demote_to_demo
    bot.execution_mode = Bot.ExecutionMode.LIVE
    bot.save()
    demote_to_demo(Bot.objects.get(pk=bot.pk), "Live drawdown 6% exceeded the 5% limit")
    n = Notification.objects.get(kind=Kind.DEMOTION)
    assert "6%" in n.body


def test_dedupe(alice):
    assert notify(alice, Kind.SYSTEM, "x", dedupe_key="k")
    assert notify(alice, Kind.SYSTEM, "x", dedupe_key="k") is None


def test_email_respects_preferences(alice):
    n = notify(alice, Kind.FILL, "Filled")
    assert deliver_now(str(n.id)) == {}  # email off by default
    prefs = prefs_for(alice)
    prefs.email_enabled = True
    prefs.save()
    assert deliver_now(str(n.id)) == {}  # fills are off for email by default
    n2 = notify(alice, Kind.BOT_ERROR, "Stopped", "boom")
    assert deliver_now(str(n2.id)) == {"email": "sent"}
    assert mail.outbox[-1].subject == "TRADΞOS: Stopped"
    deliver_now(str(n2.id))
    assert len(mail.outbox) == 1  # not sent twice


def test_telegram_link_and_delivery(alice, settings, monkeypatch):
    settings.TELEGRAM_BOT_TOKEN = "123:abc"
    settings.TELEGRAM_BOT_USERNAME = "TradeosBot"
    sent = []
    monkeypatch.setattr(services, "send_telegram",
                        lambda chat, text: sent.append((chat, text)) or "sent")
    link = api(alice).post("/api/v1/notifications/telegram/link/").data
    assert link["url"] == f"https://t.me/TradeosBot?start={link['code']}"
    assert handle_telegram_update({"message": {"text": f"/start {link['code']}",
                                               "chat": {"id": 555}}})
    prefs = prefs_for(alice)
    assert prefs.telegram_chat_id == "555" and prefs.telegram_enabled
    n = notify(alice, Kind.FILL, "BUY_1 BTC")
    assert deliver_now(str(n.id)) == {"telegram": "sent"}
    assert "BUY\\_1" in sent[-1][1]
    # The code is single-use.
    assert not handle_telegram_update({"message": {"text": f"/start {link['code']}",
                                                   "chat": {"id": 9}}})


def test_telegram_webhook_needs_secret(db, settings):
    settings.TELEGRAM_WEBHOOK_SECRET = "s3cret"
    c = APIClient()
    assert c.post("/api/v1/notifications/telegram/webhook/wrong/", {}, format="json") \
        .status_code == 404
    assert c.post("/api/v1/notifications/telegram/webhook/s3cret/", {}, format="json") \
        .status_code == 200


def test_preferences_and_mark_read(alice):
    c = api(alice)
    r = c.patch("/api/v1/notifications/preferences/",
                {"email_enabled": True, "events": {"email": {"fill": True}}}, format="json")
    assert r.status_code == 200 and r.data["effective"]["email"]["fill"] is True
    assert r.data["effective"]["email"]["wallet"] is True
    assert c.patch("/api/v1/notifications/preferences/", {"telegram_enabled": True},
                   format="json").status_code == 400
    assert c.patch("/api/v1/notifications/preferences/", {"events": {"sms": {}}},
                   format="json").status_code == 400
    c.post("/api/v1/notifications/test/")
    c.post("/api/v1/notifications/test/")
    first = c.get("/api/v1/notifications/").data["results"][0]["id"]
    assert c.post("/api/v1/notifications/read/", {"ids": [first]}, format="json").data["marked"] == 1
    assert c.post("/api/v1/notifications/read/", {}, format="json").data["marked"] == 1
    assert c.get("/api/v1/notifications/?unread=1").data["results"] == []


def test_wallet_alert(alice):
    from unittest.mock import patch

    from wallet import funding
    with patch("wallet.fx.mid_rate", return_value=D("18")):
        dep, _ = funding.start_deposit(alice, "909")
    funding.confirm_deposit(dep.reference, {"status": "success", "amount": 90900,
                                            "currency": "ZAR"})
    assert Notification.objects.filter(user=alice, kind=Kind.WALLET,
                                       title="Top-up received").exists()


def test_commission_alerts(setup):  # noqa: F811
    from marketplace.services import settle_charge
    from marketplace.tests.test_settlement import charge
    from wallet.services import seed_cash
    creator, buyer, bot = setup
    ch = charge(bot, "10")
    assert Notification.objects.filter(user=creator, title__startswith="Commission earned").exists()
    seed_cash(buyer, D("50"), reference="top")
    settle_charge(ch)
    assert Notification.objects.filter(user=buyer, title__startswith="Commission paid").exists()
    assert Notification.objects.filter(user=creator, title__startswith="Commission paid").exists()
