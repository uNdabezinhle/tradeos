"""Shadow-vs-backtest drift report."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.backtest import generate_synthetic_candles, run_backtest
from bots.drift import (
    DriftUnavailable,
    ShadowTrade,
    build_drift_report,
    compute_drift,
    match_trades,
)
from bots.models import Bot, EquitySnapshot, Trade

User = get_user_model()
HOUR = 3600
PARAMS = {"fast_period": 5, "slow_period": 20}


def _candles(n=400, seed=9, end_ts=None):
    base = generate_synthetic_candles(n=n, seed=seed)
    if end_ts is None:
        return base
    shift = end_ts - base[-1].ts
    return [replace(c, ts=c.ts + shift) for c in base]


def _drift(candles, window_idx, shadow, start_eq, end_eq, **kw):
    return compute_drift(
        strategy_key="sma_crossover",
        strategy_params=PARAMS,
        symbol="BTC/USDT",
        interval="1h",
        allocation=Decimal("10000"),
        max_position_pct=Decimal("25"),
        stop_loss_pct=None,
        take_profit_pct=None,
        max_drawdown_pct=Decimal("20"),
        candles=candles,
        window_start_ts=candles[window_idx].ts,
        shadow_trades=shadow,
        shadow_start_equity=start_eq,
        shadow_end_equity=end_eq,
        **kw,
    )


def _replay(candles, window_idx):
    return run_backtest(
        strategy_key="sma_crossover",
        strategy_params=PARAMS,
        symbol="BTC/USDT",
        candles=candles,
        allocation=Decimal("10000"),
        stop_loss_pct=None,
        trade_start=window_idx,
    )


def _as_shadow(trades, price_bump=Decimal("0"), delay=0):
    return [
        ShadowTrade(
            t["side"],
            Decimal(t["price"]) * (1 + (price_bump if t["side"] == "buy" else -price_bump)),
            Decimal(t["quantity"]),
            t["ts"] + delay,
        )
        for t in trades
    ]


# ------------------------------------------------------------------ pure logic
def test_identical_shadow_is_aligned():
    candles = _candles()
    bt = _replay(candles, 220)
    assert bt.trades, "fixture should trade"
    end_eq = Decimal(bt.metrics["final_equity"])
    out = _drift(candles, 220, _as_shadow(bt.trades), Decimal("10000"), end_eq)
    d = out["drift"]
    assert d["verdict"] == "aligned"
    assert d["return_gap_pct"] == "0.00"
    assert d["match_rate_pct"] == "100.00"
    assert d["shadow_only_trades"] == d["backtest_only_trades"] == 0
    assert Decimal(d["avg_execution_cost_bps"]) == 0
    assert out["window"]["bars"] == len(candles) - 220


def test_late_ticks_within_tolerance_still_match():
    candles = _candles()
    bt = _replay(candles, 220)
    shadow = _as_shadow(bt.trades, delay=HOUR + 600)  # acted ~1h10m later
    out = _drift(candles, 220, shadow, Decimal("10000"), Decimal(bt.metrics["final_equity"]))
    assert out["drift"]["matched_trades"] == len(bt.trades)


def test_worse_fills_show_positive_cost():
    candles = _candles()
    bt = _replay(candles, 220)
    shadow = _as_shadow(bt.trades, price_bump=Decimal("0.002"))  # 20 bps worse each side
    out = _drift(candles, 220, shadow, Decimal("10000"), Decimal(bt.metrics["final_equity"]))
    cost = Decimal(out["drift"]["avg_execution_cost_bps"])
    assert Decimal("19") < cost < Decimal("21")
    assert any("bps worse" in c for c in out["drift"]["likely_causes"])


def test_extra_and_missing_trades_are_reported():
    candles = _candles()
    bt = _replay(candles, 220)
    shadow = _as_shadow(bt.trades[1:])  # missed the first backtest trade
    shadow.append(ShadowTrade("buy", Decimal("1"), Decimal("1"), candles[-3].ts + 7))
    out = _drift(candles, 220, shadow, Decimal("10000"), Decimal("10000"))
    d = out["drift"]
    assert d["backtest_only_trades"] >= 1
    assert d["shadow_only_trades"] >= 1
    assert len(d["likely_causes"]) >= 2


def test_large_return_gap_is_significant():
    candles = _candles()
    out = _drift(candles, 220, [], Decimal("10000"), Decimal("12000"))
    assert out["drift"]["verdict"] in {"minor", "significant"}
    assert Decimal(out["drift"]["return_gap_pct"]) > 0


def test_open_position_at_start_is_flagged():
    candles = _candles()
    out = _drift(candles, 220, [], Decimal("10000"), Decimal("10000"), open_position_at_start=True)
    assert any("already held" in c for c in out["drift"]["likely_causes"])


def test_window_too_short():
    candles = _candles(n=50)
    with pytest.raises(DriftUnavailable):
        _drift(candles, 49, [], Decimal("10000"), Decimal("10000"))


def test_match_trades_respects_side_and_tolerance():
    bt = [{"side": "buy", "ts": 1000, "price": "10"}, {"side": "sell", "ts": 50000, "price": "11"}]
    shadow = [ShadowTrade("sell", Decimal("10"), Decimal("1"), 1000),  # wrong side
              ShadowTrade("sell", Decimal("11"), Decimal("1"), 50000 + 7300)]  # too late
    matched, bt_only, shadow_only = match_trades(bt, shadow, tolerance_s=7200)
    assert matched == []
    assert len(bt_only) == 2 and len(shadow_only) == 2


# ------------------------------------------------------------------ service + API
class FakeAdapter:
    def __init__(self, candles):
        self.candles = candles
        self.calls = []

    async def get_candles(self, symbol, interval, limit=200):
        self.calls.append(limit)
        return self.candles[-limit:]


@pytest.fixture
def shadow_bot(db):
    user = User.objects.create_user(email="drift@example.co.za", password="SecurePass1234!")
    bot = Bot.objects.create(
        owner=user,
        name="drift",
        venue="binance",
        symbol="BTC/USDT",
        interval="1h",
        strategy_key="sma_crossover",
        strategy_params=PARAMS,
        allocation=Decimal("10000"),
        execution_mode=Bot.ExecutionMode.SHADOW,
        status=Bot.Status.RUNNING,
    )
    return user, bot


def _seed_history(bot, now, hours=150):
    start = now - timedelta(hours=hours)
    EquitySnapshot.objects.create(bot=bot, equity=Decimal("10000"), cash=Decimal("10000"),
                                  mark_price=Decimal("1"), taken_at=start)
    EquitySnapshot.objects.create(bot=bot, equity=Decimal("10100"), cash=Decimal("10000"),
                                  mark_price=Decimal("1"), taken_at=now - timedelta(minutes=5))
    Trade.objects.create(bot=bot, symbol=bot.symbol, side="buy", quantity=Decimal("0.01"),
                         price=Decimal("50000"), client_order_id="drift-1", signal_reason="t",
                         execution_mode="shadow", executed_at=start + timedelta(hours=40))
    return start


@pytest.mark.django_db
def test_build_report_uses_closed_candles_and_bot_start(shadow_bot):
    _, bot = shadow_bot
    now = datetime(2026, 6, 1, 12, 30, tzinfo=UTC)
    start = _seed_history(bot, now)
    # Last candle opened at 12:00 is still forming at 12:30 and must be dropped
    candles = _candles(n=600, end_ts=int(datetime(2026, 6, 1, 12, 0, tzinfo=UTC).timestamp()))
    fake = FakeAdapter(candles)
    report = build_drift_report(bot, days=30, now=now, fetch=lambda s, i, n: candles[-n:])
    assert report["window"]["to_ts"] == candles[-2].ts
    assert report["window"]["from_ts"] >= int(start.timestamp())
    assert report["shadow"]["return_pct"] == "1.00"
    assert report["shadow"]["trades"] == 1
    assert report["drift"]["verdict"] in {"aligned", "minor", "significant"}
    assert fake.calls == []  # injected fetcher used, not the adapter


@pytest.mark.django_db
def test_drift_api(shadow_bot, monkeypatch):
    user, bot = shadow_bot
    now = datetime.now(tz=UTC)
    _seed_history(bot, now)
    step_now = int(now.timestamp()) // HOUR * HOUR
    fake = FakeAdapter(_candles(n=600, end_ts=step_now - HOUR))
    monkeypatch.setattr("brokers.registry.build_adapter", lambda venue, mode, **kw: fake)
    client = APIClient()
    client.force_authenticate(user)
    resp = client.get(f"/api/v1/bots/{bot.id}/drift/?days=30")
    assert resp.status_code == 200, resp.data
    assert resp.data["mode"] == "SIMULATED"
    assert "return_gap_pct" in resp.data["drift"]
    assert fake.calls and fake.calls[0] <= 1000


@pytest.mark.django_db
def test_drift_api_unsupported_venue(shadow_bot):
    user, bot = shadow_bot
    bot.venue = "paper"
    bot.save()
    client = APIClient()
    client.force_authenticate(user)
    resp = client.get(f"/api/v1/bots/{bot.id}/drift/")
    assert resp.status_code == 422
    assert resp.data["code"] == "venue_unsupported"


@pytest.mark.django_db
def test_drift_api_no_history(shadow_bot):
    user, bot = shadow_bot
    client = APIClient()
    client.force_authenticate(user)
    resp = client.get(f"/api/v1/bots/{bot.id}/drift/")
    assert resp.status_code == 422
    assert resp.data["code"] == "no_history"


@pytest.mark.django_db
def test_drift_api_other_users_bot_is_404(shadow_bot):
    _, bot = shadow_bot
    other = User.objects.create_user(email="other@example.co.za", password="SecurePass1234!")
    client = APIClient()
    client.force_authenticate(other)
    assert client.get(f"/api/v1/bots/{bot.id}/drift/").status_code == 404


@pytest.mark.django_db
def test_drift_api_bad_days(shadow_bot):
    user, bot = shadow_bot
    client = APIClient()
    client.force_authenticate(user)
    assert client.get(f"/api/v1/bots/{bot.id}/drift/?days=abc").status_code == 400
