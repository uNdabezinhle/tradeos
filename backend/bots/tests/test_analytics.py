"""Per-bot analytics, cross-bot comparison and bot duplication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.analytics import (
    bot_analytics,
    downsample,
    max_drawdown_pct,
    rejection_reasons,
    round_trips,
)
from bots.models import Bot, EquitySnapshot, Position, RiskRejection, Trade

User = get_user_model()
D = Decimal
NOW = datetime(2026, 6, 30, 12, 0, tzinfo=UTC)


_COUNTER = iter(range(1, 1_000_000))


def _trade(bot, side, qty, price, at, fee="0"):
    return Trade.objects.create(
        bot=bot, symbol=bot.symbol, side=side, quantity=D(qty), price=D(price), fee=D(fee),
        client_order_id=f"t-{next(_COUNTER)}", signal_reason="test", execution_mode=bot.execution_mode,
        executed_at=at,
    )


@pytest.fixture
def owner(db):
    return User.objects.create_user(email="an@example.co.za", password="SecurePass1234!")


@pytest.fixture
def bot(owner):
    return Bot.objects.create(
        owner=owner, name="Alpha", venue="paper", symbol="BTC/USDT", interval="1h",
        strategy_key="sma_crossover", strategy_params={"fast_period": 5, "slow_period": 20},
        allocation=D("1000"), max_position_pct=D("50"), stop_loss_pct=D("5"),
        execution_mode=Bot.ExecutionMode.SHADOW, status=Bot.Status.RUNNING,
        last_tick_at=NOW,
    )


@pytest.fixture
def history(bot):
    """10 days of hourly ticks; two closed round trips (one win, one loss), one open."""
    start = NOW - timedelta(days=10)
    equity, mark = D("1000"), D("100")
    for h in range(240):
        mark = D("100") + D(h % 48) / 4 - D("6")  # oscillates 94..105.75
        equity = D("1000") + D(h) / 4  # steady climb with a dip below
        if 100 <= h < 120:
            equity -= D("60")  # drawdown episode
        EquitySnapshot.objects.create(bot=bot, equity=equity, cash=D("1000"), mark_price=mark,
                                      taken_at=start + timedelta(hours=h))
    # Win: buy 2 @100, add 1 @ 98 (avg 99.33), sell 3 @ 110 -> +32 minus fees 0.6
    _trade(bot, "buy", "2", "100", start + timedelta(hours=5), "0.2")
    _trade(bot, "buy", "1", "98", start + timedelta(hours=8), "0.1")
    _trade(bot, "sell", "3", "110", start + timedelta(hours=30), "0.3")
    # Loss: buy 2 @ 105, scale out 1 @ 100 then 1 @ 101 -> -9 minus fees 0.4
    _trade(bot, "buy", "2", "105", start + timedelta(hours=50), "0.2")
    _trade(bot, "sell", "1", "100", start + timedelta(hours=60), "0.1")
    _trade(bot, "sell", "1", "101", start + timedelta(hours=70), "0.1")
    # Open: buy 1 @ 99
    _trade(bot, "buy", "1", "99", start + timedelta(hours=200), "0.1")
    Position.objects.create(bot=bot, symbol=bot.symbol, quantity=D("1"),
                            average_entry=D("99"), realised_pnl=D("22.6"))
    for pct in ("21.5", "22.9"):
        RiskRejection.objects.create(bot=bot, reason=f"Drawdown {pct}% exceeds limit 20% — new entries blocked")
    RiskRejection.objects.create(bot=bot, reason="No position to exit")
    return bot


# ------------------------------------------------------------------ pure helpers
def test_round_trips_handle_adds_scale_outs_and_fees(history):
    trips, open_trip = round_trips(list(Trade.objects.filter(bot=history).order_by("executed_at")))
    assert len(trips) == 2
    win, loss = trips
    assert win.entries == 2 and win.pnl == D("31.4")  # 330 - 298.3
    assert loss.pnl == D("-9.4")  # 201 - 0.2 - 210.2
    assert loss.hours == 20
    assert D(open_trip["quantity"]) == 1 and open_trip["entries"] == 1


def test_sell_without_entry_is_ignored(bot):
    _trade(bot, "sell", "1", "100", NOW)
    trips, open_trip = round_trips(list(Trade.objects.filter(bot=bot)))
    assert trips == [] and open_trip is None


def test_max_drawdown_and_downsample():
    assert max_drawdown_pct([D("100"), D("120"), D("90"), D("130")]) == D("25")
    pts = list(range(1000))
    out = downsample(pts, 300)
    assert len(out) == 300 and out[0] == 0 and out[-1] == 999


def test_rejection_reasons_group_ignoring_numbers():
    rows = ["Drawdown 21.5% exceeds limit 20%", "Drawdown 30% exceeds limit 20%", "No position"]
    out = rejection_reasons(rows)
    assert out[0] == {"reason": "Drawdown # exceeds limit #", "count": 2}


# ------------------------------------------------------------------ dashboard
@pytest.mark.django_db
def test_bot_analytics_full_dashboard(history):
    a = bot_analytics(history, "all", now=NOW)
    s = a["summary"]
    assert a["simulated"] is True and "simulated" in a["disclaimer"].lower()
    assert s["equity"] == "1059.75"  # 1000 + 239/4
    assert s["total_return_pct"] == "5.98"
    assert D(s["max_drawdown_pct"]) > D("5")
    assert s["realised_pnl"] == "22.60"
    assert s["fees_paid"] == "1.10"
    assert s["sharpe"] is not None and s["volatility_pct"] is not None
    assert s["buy_and_hold_return_pct"] is not None

    t = a["trades"]
    assert t["closed_trades"] == 2 and t["wins"] == 1 and t["losses"] == 1
    assert t["win_rate_pct"] == "50.00"
    assert t["profit_factor"] == "3.34"  # 31.4 / 9.4
    assert t["best_trade"] == "31.40" and t["worst_trade"] == "-9.40"
    assert t["fills"] == 7 and t["buys"] == 4 and t["sells"] == 3
    assert t["recent_round_trips"][0]["pnl"] == "-9.40"  # newest first

    p = a["position"]
    assert p["quantity"] == "1.000000000000"
    assert p["open_trade"]["entries"] == 1
    assert p["deployed_pct_of_allocation"] == "9.90"

    act = a["activity"]
    assert act["ticks"] == 240 and act["risk_rejections"] == 3
    assert act["top_rejection_reasons"][0]["count"] == 2

    assert len(a["equity_curve"]) == 240
    assert {"t", "equity", "drawdown_pct"} <= set(a["equity_curve"][0])
    assert len(a["daily_pnl"]) == 11  # 10 days spanning 11 calendar dates


@pytest.mark.django_db
def test_range_filters_window(history):
    week = bot_analytics(history, "7d", now=NOW)
    assert week["activity"]["ticks"] < 240
    assert week["trades"]["closed_trades"] == 0  # both round trips were > 7 days ago
    with pytest.raises(ValueError):
        bot_analytics(history, "1y", now=NOW)


@pytest.mark.django_db
def test_empty_bot_is_safe(bot):
    a = bot_analytics(bot, "30d")
    assert a["summary"]["equity"] == "1000.00"
    assert a["summary"]["sharpe"] is None
    assert a["trades"]["closed_trades"] == 0 and a["trades"]["win_rate_pct"] is None
    assert a["equity_curve"] == [] and a["daily_pnl"] == []


@pytest.mark.django_db
def test_long_history_is_downsampled(bot):
    start = NOW - timedelta(days=60)
    EquitySnapshot.objects.bulk_create([
        EquitySnapshot(bot=bot, equity=D("1000") + i, cash=D("1000"), mark_price=D("100"),
                       taken_at=start + timedelta(hours=i))
        for i in range(1200)
    ])
    a = bot_analytics(bot, "all", now=NOW)
    assert len(a["equity_curve"]) == 300
    assert a["equity_curve"][-1]["equity"] == "2199.00"


# ------------------------------------------------------------------ API
@pytest.fixture
def client(owner):
    c = APIClient()
    c.force_authenticate(owner)
    return c


@pytest.mark.django_db
def test_analytics_api(client, history):
    r = client.get(f"/api/v1/bots/{history.id}/analytics/?range=all")
    assert r.status_code == 200
    assert r.data["trades"]["closed_trades"] == 2
    assert client.get(f"/api/v1/bots/{history.id}/analytics/?range=bad").status_code == 400


@pytest.mark.django_db
def test_analytics_is_owner_only(history):
    other = User.objects.create_user(email="x@example.co.za", password="SecurePass1234!")
    c = APIClient()
    c.force_authenticate(other)
    assert c.get(f"/api/v1/bots/{history.id}/analytics/").status_code == 404


@pytest.mark.django_db
def test_compare_api_lists_all_bots_with_limits(client, history, owner):
    Bot.objects.create(owner=owner, name="Beta", venue="paper", symbol="ETH/USDT",
                       strategy_key="rsi_mean_reversion", allocation=D("500"))
    r = client.get("/api/v1/bots/compare/?range=all")
    assert r.status_code == 200
    names = [b["name"] for b in r.data["bots"]]
    assert set(names) == {"Alpha", "Beta"}
    alpha = next(b for b in r.data["bots"] if b["name"] == "Alpha")
    assert alpha["closed_trades"] == 2 and len(alpha["sparkline"]) == 30
    limits = r.data["limits"]
    assert limits["shadow_bots"]["used"] == 2
    assert "limit" in limits["shadow_bots"]


@pytest.mark.django_db
def test_duplicate_creates_draft_shadow_copy(client, history):
    history.execution_mode = Bot.ExecutionMode.SHADOW
    history.save()
    r = client.post(f"/api/v1/bots/{history.id}/duplicate/",
                    {"strategy_params": {"fast_period": 10, "slow_period": 30}}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["name"] == "Alpha (copy)"
    copy = Bot.objects.get(id=r.data["id"])
    assert copy.status == Bot.Status.DRAFT
    assert copy.allocation == 0
    assert copy.execution_mode == Bot.ExecutionMode.SHADOW
    assert copy.strategy_params == {"fast_period": 10, "slow_period": 30}
    assert copy.stop_loss_pct == history.stop_loss_pct


@pytest.mark.django_db
def test_duplicate_validates_params_and_tier_limit(client, history, owner):
    bad = client.post(f"/api/v1/bots/{history.id}/duplicate/",
                      {"strategy_params": {"fast_period": 50, "slow_period": 20}}, format="json")
    assert bad.status_code == 400
    # Free tier allows 2 active shadow bots: Alpha + one copy, then the limit hits
    assert client.post(f"/api/v1/bots/{history.id}/duplicate/").status_code == 201
    over = client.post(f"/api/v1/bots/{history.id}/duplicate/")
    assert over.status_code == 400
    assert "limit" in str(over.data).lower()


@pytest.mark.django_db
def test_duplicate_to_another_venue_keeps_config(client, history):
    from billing.models import get_or_create_subscription

    sub = get_or_create_subscription(history.owner)
    sub.tier = "trader"  # free tier is paper-only
    sub.save()
    history.execution_mode = Bot.ExecutionMode.SHADOW
    history.trailing_stop_pct = D("2")
    history.news_pause_minutes = 30
    history.news_pause_regions = ["US"]
    history.save()
    r = client.post(f"/api/v1/bots/{history.id}/duplicate/",
                    {"venue": "binance", "name": "Alpha on Binance"}, format="json")
    assert r.status_code == 201, r.data
    copy = Bot.objects.get(id=r.data["id"])
    assert copy.venue == "binance" and copy.symbol == history.symbol
    assert copy.strategy_key == history.strategy_key
    assert copy.strategy_params == history.strategy_params
    assert copy.trailing_stop_pct == D("2") and copy.news_pause_minutes == 30
    assert copy.execution_mode == Bot.ExecutionMode.SHADOW


@pytest.mark.django_db
def test_duplicate_to_venue_without_that_symbol_is_rejected(client, history):
    r = client.post(f"/api/v1/bots/{history.id}/duplicate/",
                    {"venue": "metatrader"}, format="json")
    assert r.status_code == 400
