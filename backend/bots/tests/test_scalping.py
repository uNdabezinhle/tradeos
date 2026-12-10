"""Scalping: EMA scalper, max hold, between-candle exits, cost-aware validation."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from bots.backtest import run_backtest
from bots.engine import run_risk_check_sync, run_tick_sync
from bots.models import Bot, Position, Trade
from bots.risk import Intent, RiskContext, RiskManager, Signal
from bots.strategies import Candle, get_strategy
from bots.tasks import fast_risk_checks
from brokers.base import Candle as VenueCandle
from brokers.base import Quote
from brokers.paper import PaperBroker
from wallet.services import allocate_to_bot, seed_cash

User = get_user_model()
D = Decimal


def _c(closes):
    return [Candle(D(str(c)), D(str(c)), D(str(c)), D(str(c)), D(1), 1_700_000_000 + i * 60)
            for i, c in enumerate(closes)]


# ------------------------------------------------------------------ strategy
def test_ema_scalp_long_entry_needs_rsi_in_band():
    s = get_strategy("ema_scalp")
    p = {"fast_period": 3, "slow_period": 6, "rsi_period": 3,
         "rsi_long_min": 50, "rsi_long_max": 99}
    up = _c([10, 9.8, 9.6, 9.5, 9.4, 9.3, 9.2, 9.1, 9.3, 9.9])
    assert s.evaluate(up, p).intent == Intent.ENTER_LONG
    p_strict = {**p, "rsi_long_max": 55}  # momentum too hot → skip
    assert s.evaluate(up, p_strict).intent == Intent.HOLD


def test_ema_scalp_short_side_mirrors():
    s = get_strategy("ema_scalp")
    p = {"fast_period": 3, "slow_period": 6, "rsi_period": 3,
         "rsi_long_min": 60, "rsi_long_max": 99}  # short band: RSI 1..40
    down = _c([9, 9.2, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.7, 9.1])
    assert s.evaluate_short(down, p).intent == Intent.ENTER_SHORT
    assert s.evaluate(down, p).intent == Intent.EXIT_LONG
    assert s.supports_short
    with pytest.raises(ValueError):
        s.evaluate(down, {**p, "fast_period": 6, "slow_period": 6})


# ------------------------------------------------------------------ risk
def _ctx(**kw):
    base = dict(allocation=D("1000"), cash=D("1000"), position_quantity=D("1"),
                average_entry=D("100"), mark_price=D("100.1"), peak_equity=D("1000"),
                equity=D("1000"), max_position_pct=D("50"), stop_loss_pct=D("0.5"),
                take_profit_pct=D("0.6"), max_drawdown_pct=D("20"))
    base.update(kw)
    return RiskContext(**base)


def test_time_exit_after_max_hold():
    r = RiskManager()
    assert r.forced_exit(_ctx(held_seconds=600, max_hold_seconds=900)) is None
    d = r.forced_exit(_ctx(held_seconds=900, max_hold_seconds=900))
    assert d.intent == Intent.EXIT_LONG and d.reason.startswith("Time exit after 15 min")
    d = r.forced_exit(_ctx(position_quantity=D("-1"), held_seconds=901, max_hold_seconds=900))
    assert d.intent == Intent.EXIT_SHORT


def test_stop_loss_beats_time_exit():
    d = RiskManager().forced_exit(_ctx(mark_price=D("99"), held_seconds=999, max_hold_seconds=1))
    assert d.reason.startswith("Stop-loss")


# ------------------------------------------------------------------ backtest
def test_backtest_time_exits_cap_holding():
    candles = [VenueCandle(open=D(100), high=D(100), low=D(100), close=D(100), volume=D(1),
                           ts=1_700_000_000 + i * 60) for i in range(60)]
    sig = Signal(Intent.ENTER_LONG, reason="in")
    with patch("bots.strategies.SmaCrossoverStrategy.evaluate", return_value=sig):
        r = run_backtest(strategy_key="sma_crossover", strategy_params={}, symbol="X/USDT",
                         candles=candles, allocation=D("1000"), stop_loss_pct=D("5"),
                         max_position_pct=D("50"), max_hold_seconds=600)
    assert r.metrics["time_exits"] >= 4


# ------------------------------------------------------------------ engine
@pytest.fixture
def scalper(db):
    user = User.objects.create_user(email="scalp@example.co.za", password="SecurePass1234!")
    seed_cash(user, D("10000"), reference="seed-scalp")
    bot = Bot.objects.create(
        owner=user, name="Scalper", venue="paper", symbol="BTC/USDT", interval="1m",
        strategy_key="ema_scalp", strategy_params={}, allocation=D("0"),
        max_position_pct=D("50"), stop_loss_pct=D("0.5"), take_profit_pct=D("0.6"),
        max_drawdown_pct=D("90"), max_hold_minutes=15,
        execution_mode=Bot.ExecutionMode.SHADOW, status=Bot.Status.RUNNING,
    )
    allocate_to_bot(user, bot, D("5000"))
    bot.refresh_from_db()
    return bot


def _broker(mid):
    b = PaperBroker()
    b.set_quote(Quote(symbol="BTC/USDT", bid=D(mid) - 1, ask=D(mid) + 1, ts=0))
    return b


@pytest.mark.django_db
def test_entry_records_open_time_and_exit_clears_it(scalper):
    class S:
        supports_short = False

        def evaluate(self, c, p):
            return Signal(Intent.ENTER_LONG, reason="cross")

        def evaluate_short(self, c, p):
            return Signal(Intent.HOLD)

    with patch("bots.engine.get_strategy", return_value=S()), \
            patch("bots.engine._build_adapter_for_bot", return_value=_broker("90000")):
        run_tick_sync(scalper.id)
    pos = Position.objects.get(bot=scalper)
    assert pos.quantity > 0 and pos.opened_at is not None


@pytest.mark.django_db
def test_risk_check_takes_profit_on_live_price(scalper):
    Position.objects.create(bot=scalper, symbol="BTC/USDT", quantity=D("0.01"),
                            average_entry=D("90000"), opened_at=timezone.now())
    with patch("bots.engine._build_adapter_for_bot", return_value=_broker("90700")):  # +0.78%
        r = run_risk_check_sync(scalper.id)
    assert r["exit"] is True and r["reason"].startswith("Take-profit")
    pos = Position.objects.get(bot=scalper)
    assert pos.quantity == 0 and pos.opened_at is None and pos.realised_pnl > 0


@pytest.mark.django_db
def test_risk_check_time_exit_and_no_op(scalper):
    Position.objects.create(bot=scalper, symbol="BTC/USDT", quantity=D("0.01"),
                            average_entry=D("90000"), opened_at=timezone.now())
    with patch("bots.engine._build_adapter_for_bot", return_value=_broker("90050")):
        assert run_risk_check_sync(scalper.id)["exit"] is False
    Position.objects.filter(bot=scalper).update(opened_at=timezone.now() - timedelta(minutes=16))
    with patch("bots.engine._build_adapter_for_bot", return_value=_broker("90050")):
        r = run_risk_check_sync(scalper.id)
    assert r["exit"] and r["reason"].startswith("Time exit")
    assert Trade.objects.filter(bot=scalper, side="sell").count() == 1


@pytest.mark.django_db
def test_fast_dispatch_only_picks_scalpers_with_positions(scalper):
    slow = Bot.objects.create(owner=scalper.owner, name="slow", venue="paper", symbol="BTC/USDT",
                              interval="1h", strategy_key="sma_crossover", strategy_params={},
                              status=Bot.Status.RUNNING)
    Position.objects.create(bot=slow, symbol="BTC/USDT", quantity=D("1"), average_entry=D("1"))
    with patch("bots.tasks.risk_check_bot.delay") as delay:
        assert fast_risk_checks()["dispatched"] == 0  # scalper is flat
        Position.objects.create(bot=scalper, symbol="BTC/USDT", quantity=D("-0.01"),
                                average_entry=D("90000"))
        assert fast_risk_checks()["dispatched"] == 1
    delay.assert_called_once_with(str(scalper.id))


# ------------------------------------------------------------------ API
@pytest.fixture
def client(db):
    from billing.models import get_or_create_subscription

    user = User.objects.create_user(email="scalpapi@example.co.za", password="SecurePass1234!")
    sub = get_or_create_subscription(user)
    sub.tier = "trader"
    sub.save()
    c = APIClient()
    c.force_authenticate(user)
    return c


def _create(client, **kw):
    body = {"name": "s", "venue": "binance_futures", "symbol": "BTC/USDT", "interval": "1m",
            "strategy_key": "ema_scalp", "strategy_params": {}, "stop_loss_pct": "0.3",
            "take_profit_pct": "0.4", "max_hold_minutes": 15, **kw}
    return client.post("/api/v1/bots/", body, format="json")


def test_scalping_bot_created(client):
    r = _create(client)
    assert r.status_code == 201, r.data
    assert r.data["max_hold_minutes"] == 15 and r.data["interval"] == "1m"


@pytest.mark.parametrize("kw,field", [
    ({"take_profit_pct": None}, "take_profit_pct"),
    ({"stop_loss_pct": None}, "stop_loss_pct"),
    ({"take_profit_pct": "0.15"}, "take_profit_pct"),  # futures cost ~0.1% → need ≥0.2%
    ({"venue": "binance", "take_profit_pct": "0.3"}, "take_profit_pct"),  # spot ≥0.4%
    ({"interval": "2m"}, "interval"),
    ({"max_hold_minutes": 0}, "max_hold_minutes"),
])
def test_scalping_validation(client, kw, field):
    r = _create(client, **kw)
    assert r.status_code == 400 and field in r.data, r.data


def test_synthetic_candles_scale_with_interval_and_keep_small_prices():
    from bots.backtest import generate_synthetic_candles

    pepe = generate_synthetic_candles(n=50, start_price=D("0.00001"), seed=3)
    assert all(D("0") < c.close < D("0.0001") for c in pepe)  # not clamped to 1
    hourly = generate_synthetic_candles(n=200, seed=1)
    minute = generate_synthetic_candles(n=200, seed=1, step_seconds=60)
    move = lambda cs: max(abs(b.close / a.close - 1) for a, b in zip(cs, cs[1:], strict=False))  # noqa: E731
    assert move(minute) < move(hourly) / 5
    assert minute[1].ts - minute[0].ts == 60
