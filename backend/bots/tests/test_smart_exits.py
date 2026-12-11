"""Smarter exits: trailing stop, break-even stop, take-profit ladder."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots import engine
from bots.backtest import run_backtest
from bots.exits import clean_ladder
from bots.models import Bot, Position, Trade
from bots.risk import Intent, RiskContext, RiskManager, Signal
from bots.tests.test_grid import FakeAdapter, candles

User = get_user_model()
D = Decimal
R = RiskManager()


def ctx(**kw):
    base = dict(allocation=D("1000"), cash=D("1000"), position_quantity=D("1"),
                average_entry=D("100"), mark_price=D("100"), peak_equity=D("1000"),
                equity=D("1000"), max_position_pct=D("100"), stop_loss_pct=D("20"),
                take_profit_pct=None, max_drawdown_pct=D("90"))
    return RiskContext(**{**base, **kw})


def test_trailing_stop_long_and_short():
    assert R.forced_exit(ctx(trailing_stop_pct=D("5"), extreme_price=D("120"),
                             mark_price=D("115"))) is None  # 4.2% back
    d = R.forced_exit(ctx(trailing_stop_pct=D("5"), extreme_price=D("120"), mark_price=D("114")))
    assert d.intent == Intent.EXIT_LONG and d.reason.startswith("Trailing stop")
    d = R.forced_exit(ctx(position_quantity=D("-1"), trailing_stop_pct=D("5"),
                          extreme_price=D("80"), mark_price=D("84.5")))
    assert d.intent == Intent.EXIT_SHORT and "low" in d.reason


def test_breakeven_only_when_armed():
    assert R.forced_exit(ctx(mark_price=D("99.9"))) is None
    d = R.forced_exit(ctx(mark_price=D("99.9"), breakeven_armed=True))
    assert d.reason.startswith("Break-even stop")


def test_ladder_steps_sell_share_of_opening_size():
    ladder = ((D("3"), D("50")), (D("6"), D("25")))
    d = R.forced_exit(ctx(mark_price=D("103.5"), tp_ladder=ladder, initial_quantity=D("1")))
    assert d.ladder_step == 0 and d.exit_fraction == D("0.5")
    # Second step after the first sold half: 25% of the original = half of what's left.
    d = R.forced_exit(ctx(position_quantity=D("0.5"), mark_price=D("107"), tp_ladder=ladder,
                          ladder_done=frozenset({0}), initial_quantity=D("1")))
    assert d.ladder_step == 1 and d.exit_fraction == D("0.5")
    assert R.forced_exit(ctx(mark_price=D("102"), tp_ladder=ladder)) is None


def test_clean_ladder():
    assert clean_ladder([{"at_pct": 6, "sell_pct": 25}, {"at_pct": 3, "sell_pct": 50}])[0][
        "at_pct"] == "3"
    for bad in ([{"at_pct": 3, "sell_pct": 80}, {"at_pct": 4, "sell_pct": 30}],
                [{"at_pct": 3}], [{"at_pct": 3, "sell_pct": 10}] * 2, "x",
                [{"at_pct": 1, "sell_pct": 1}] * 6):
        with pytest.raises(ValueError):
            clean_ladder(bad)


class AlwaysBuy:
    supports_short = False
    fire = True

    def evaluate(self, c, p):
        if not AlwaysBuy.fire:
            return Signal(Intent.HOLD, reason="hold")
        return Signal(Intent.ENTER_LONG, reason="test entry")

    def validate_params(self, p):
        return p


@pytest.fixture
def live_bot(db, monkeypatch):
    u = User.objects.create_user(email="x@example.co.za", password="SecurePass1234!")
    bot = Bot.objects.create(owner=u, name="X", venue="paper", symbol="BTC/USDT", interval="1h",
                             strategy_key="sma_crossover",
                             strategy_params={"fast_period": 5, "slow_period": 20},
                             allocation=D("1000"), max_position_pct=D("100"),
                             stop_loss_pct=D("30"), max_drawdown_pct=D("90"),
                             status=Bot.Status.RUNNING, trailing_stop_pct=D("5"),
                             take_profit_ladder=[{"at_pct": "10", "sell_pct": "50"}])
    fake = FakeAdapter()
    monkeypatch.setattr(engine, "_build_adapter_for_bot", lambda b: fake)
    monkeypatch.setattr(engine, "get_strategy", lambda k: AlwaysBuy())
    return bot, fake


def tick(bot, fake, mark):
    fake.mark = D(str(mark))
    fake.ts += 3600
    return engine.run_tick_sync(bot.id)


def test_engine_ladder_then_trailing(live_bot):
    bot, fake = live_bot
    AlwaysBuy.fire = True
    tick(bot, fake, 100)
    AlwaysBuy.fire = False
    pos = Position.objects.get(bot=bot)
    assert pos.quantity == D("10") and pos.extreme_price == D("100")
    assert pos.exit_state["initial"] == "10"
    tick(bot, fake, 111)  # +11%: ladder sells half
    pos.refresh_from_db()
    assert pos.quantity == D("5") and pos.exit_state["ladder"] == [0]
    assert Trade.objects.filter(bot=bot, signal_reason__startswith="Take-profit step").count() == 1
    tick(bot, fake, 120)  # new high; ladder doesn't fire twice
    pos.refresh_from_db()
    assert pos.quantity == D("5") and pos.extreme_price == D("120")
    out = engine.run_risk_check_sync(bot.id)  # unchanged price between candles: no exit
    assert out["exit"] is False
    fake.mark = D("113")  # 5.8% off the high, checked between candles
    out = engine.run_risk_check_sync(bot.id)
    assert out["exit"] and out["reason"].startswith("Trailing stop")
    pos.refresh_from_db()
    assert pos.quantity == 0 and pos.exit_state == {} and pos.extreme_price is None


def test_backtest_trailing_beats_plain_stop_on_round_trip():
    up_down = [100 + i for i in range(40)] + [140 - i for i in range(40)]
    kw = {"strategy_key": "dca_accumulate", "strategy_params": {"every_n_bars": 1,
          "tranche_pct": 100}, "symbol": "BTC/USDT", "candles": candles(up_down),
          "allocation": D("10000"), "max_position_pct": D("90"), "stop_loss_pct": D("50")}
    plain = run_backtest(**kw)
    trailed = run_backtest(**kw, trailing_stop_pct=D("5"))
    assert D(trailed.metrics["total_return_pct"]) > D(plain.metrics["total_return_pct"])
    assert any(t["signal_reason"].startswith("Trailing stop") for t in trailed.trades)
    laddered = run_backtest(**kw, take_profit_ladder=[{"at_pct": 10, "sell_pct": 50}])
    assert any(t["signal_reason"].startswith("Take-profit step") for t in laddered.trades)


def test_api_validation(db):
    u = User.objects.create_user(email="v@example.co.za", password="SecurePass1234!")
    c = APIClient()
    c.force_authenticate(u)
    body = {"name": "b", "venue": "paper", "symbol": "BTC/USDT", "interval": "1h",
            "strategy_key": "sma_crossover", "trailing_stop_pct": "4",
            "breakeven_trigger_pct": "2",
            "take_profit_ladder": [{"at_pct": 5, "sell_pct": 50}]}
    r = c.post("/api/v1/bots/", body, format="json")
    assert r.status_code == 201, r.data
    assert r.data["take_profit_ladder"] == [{"at_pct": "5", "sell_pct": "50"}]
    assert c.post("/api/v1/bots/", {**body, "trailing_stop_pct": "80"},
                  format="json").status_code == 400
    assert c.post("/api/v1/bots/", {**body, "take_profit_ladder": [{"at_pct": 5}]},
                  format="json").status_code == 400
