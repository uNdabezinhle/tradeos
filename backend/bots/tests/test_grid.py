"""Grid trading: line maths, step logic, backtest, engine path, validation."""

from __future__ import annotations

import math
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots import engine
from bots import grid as G
from bots.backtest import run_backtest
from bots.models import Bot, Position, Trade
from brokers.base import Candle, OrderResult, Quote

User = get_user_model()
D = Decimal
P = {"levels": 4, "range_pct": 10.0, "lower_price": 0.0, "upper_price": 0.0, "geometric": 0}


def test_lines_and_spacing():
    assert G.plan_prices(D("90"), D("110"), 4, False) == [D("90"), D("95"), D("100"), D("105"),
                                                         D("110")]
    geo = G.plan_prices(D("100"), D("400"), 2, True)
    assert geo[1] == D("200")
    assert G.bounds(P, D("100")) == (D("90"), D("110"))
    assert G.bounds({**P, "lower_price": 50, "upper_price": 60}, D("100")) == (D("50"), D("60"))
    assert round(G.spacing_pct(P), 2) == D("4.76")  # 95→90 is the tightest gap


BUDGET = D("1000")


def run(state, mark, qty, budget=BUDGET, **kw):
    return G.step(params=P, state=state, mark=D(str(mark)), position_qty=qty, budget=budget,
                  **kw)


def test_no_buys_on_start_then_buy_on_fall_and_sell_one_line_up():
    r = run({}, 100, D("0"))
    assert r.actions == [] and r.state["ref"] == "100"
    r = run(r.state, 99, D("0"))  # crossed the 100 line (level 2)
    assert [(a.side, a.levels) for a in r.actions] == [("buy", [2])]
    lot = r.actions[0].quantity
    assert lot == (D("250") / D("99")).quantize(G.Q, rounding="ROUND_DOWN")
    r = run(r.state, 104, lot)  # not yet at 105
    assert r.actions == []
    r = run(r.state, 105.5, lot)
    assert [(a.side, a.levels, a.quantity) for a in r.actions] == [("sell", [2], lot)]
    assert r.state["lots"] == {} and r.state["cycles"] == 1


def test_gap_down_fills_every_crossed_line_and_budget_cap():
    s = run({}, 100, D("0")).state
    r = run(s, 89, D("0"))  # through 100, 95, 90
    assert r.actions[0].levels == [0, 1, 2]
    r2 = run(s, 89, D("0"), buy_cap=D("500"))  # room for two slots: keep the highest
    assert r2.actions[0].levels == [1, 2]
    r3 = run(s, 89, D("0"), buys_blocked="guard")
    assert r3.actions == [] and r3.state["blocked"] == "guard"


def test_lots_cleared_after_stop_loss_and_scaled_on_mismatch():
    s = run({}, 100, D("0")).state
    s = run(s, 94, D("0")).state
    assert set(s["lots"]) == {"1", "2"}
    held = sum(D(v) for v in s["lots"].values())
    assert run(s, 94, D("0")).state["lots"] == {}  # position closed elsewhere
    halved = run(s, 94, held / 2).state["lots"]
    assert sum(D(v) for v in halved.values()) <= held / 2


def test_changing_params_resets_grid():
    s = run({}, 100, D("0")).state
    s = run(s, 94, D("0")).state
    r = G.step(params={**P, "levels": 8}, state=s, mark=D("94"), position_qty=D("1"),
               budget=D("1000"))
    assert r.state["lots"] == {} and r.state["ref"] == "94"


def candles(prices):
    return [Candle(D(str(p)), D(str(p)), D(str(p)), D(str(p)), D("1"), i * 3600)
            for i, p in enumerate(prices)]


def test_backtest_profits_in_a_range_and_stops_out_in_a_crash():
    wave = [100 + 8 * math.sin(i / 6) for i in range(300)]
    res = run_backtest(strategy_key="grid", strategy_params=P, symbol="BTC/USDT",
                       candles=candles(wave), allocation=D("10000"),
                       max_position_pct=D("100"), stop_loss_pct=D("15"))
    m = res.metrics
    assert m["grid_cycles"] > 10 and D(m["total_return_pct"]) > 0
    crash = [100 - i * 0.3 for i in range(150)]
    res = run_backtest(strategy_key="grid", strategy_params=P, symbol="BTC/USDT",
                       candles=candles(crash), allocation=D("10000"),
                       max_position_pct=D("100"), stop_loss_pct=D("10"))
    assert any("Stop-loss" in t["signal_reason"] for t in res.trades)
    assert D(res.metrics["total_return_pct"]) < 0


# ------------------------------------------------------------------ engine
class FakeAdapter:
    supports_reduce_only = False

    def __init__(self):
        self.mark = D("100")
        self.ts = 3600 * 10
        self.orders = []

    async def get_candles(self, symbol, interval, limit=220):
        return [Candle(self.mark, self.mark, self.mark, self.mark, D("1"), self.ts - 3600 * k)
                for k in range(30, 0, -1)]

    async def get_quote(self, symbol):
        return Quote(symbol, self.mark, self.mark, self.ts)

    async def place_order(self, *, symbol, side, quantity, client_order_id, **kw):
        self.orders.append((side, quantity))
        return OrderResult(client_order_id, "x", symbol, side, quantity, self.mark, D("0"),
                           "USDT", "filled")

    async def aclose(self):
        pass


@pytest.fixture
def grid_bot(db, monkeypatch):
    u = User.objects.create_user(email="g@example.co.za", password="SecurePass1234!")
    bot = Bot.objects.create(owner=u, name="Grid", venue="paper", symbol="BTC/USDT",
                             interval="1h", strategy_key="grid", strategy_params=P,
                             allocation=D("1000"), max_position_pct=D("100"),
                             stop_loss_pct=D("20"), max_drawdown_pct=D("90"),
                             status=Bot.Status.RUNNING)
    fake = FakeAdapter()
    monkeypatch.setattr(engine, "_build_adapter_for_bot", lambda b: fake)
    return bot, fake


def tick(bot, fake, mark):
    fake.mark = D(str(mark))
    fake.ts += 3600
    return engine.run_tick_sync(bot.id)


def test_engine_grid_cycle(grid_bot):
    bot, fake = grid_bot
    assert tick(bot, fake, 100)["reason"] == "Grid: no line crossed"
    out = tick(bot, fake, 94)
    assert out["fills"][0]["side"] == "buy" and out["grid"]["holding_levels"] == [1, 2]
    pos = Position.objects.get(bot=bot)
    assert pos.quantity > 0
    out = tick(bot, fake, 101)  # 100 reached: level 1 (95→100) sells; level 2 waits for 105
    assert out["fills"][0]["side"] == "sell" and out["grid"]["holding_levels"] == [2]
    out = tick(bot, fake, 106)
    assert out["grid"]["holding_levels"] == [] and out["grid"]["cycles"] == 2
    assert Position.objects.get(bot=bot).quantity == 0
    assert Trade.objects.filter(bot=bot).count() == 3
    # Same candle again: nothing happens twice.
    assert engine.run_tick_sync(bot.id)["reason"] == "Grid: candle already processed"


def test_engine_grid_respects_kill_switch_and_stop_loss(grid_bot):
    from bots.guard import guard_for
    bot, fake = grid_bot
    tick(bot, fake, 100)
    g = guard_for(bot.owner)
    g.scope, g.kill_switch = "all", True
    g.save()
    out = tick(bot, fake, 94)
    assert "fills" not in out and "kill switch" in out["guard"]
    g.kill_switch = False
    g.save()
    tick(bot, fake, 100)
    tick(bot, fake, 94)
    assert Position.objects.get(bot=bot).quantity > 0
    out = tick(bot, fake, 70)  # -25%: stop-loss closes everything on the normal path
    assert Position.objects.get(bot=bot).quantity == 0
    assert "Stop-loss" in Trade.objects.filter(bot=bot).latest("executed_at").signal_reason


def test_serializer_rejects_tight_grid(db):
    u = User.objects.create_user(email="s@example.co.za", password="SecurePass1234!")
    c = APIClient()
    c.force_authenticate(u)
    body = {"name": "g", "venue": "paper", "symbol": "BTC/USDT", "interval": "1h",
            "strategy_key": "grid", "strategy_params": {**P, "levels": 100, "range_pct": 2}}
    r = c.post("/api/v1/bots/", body, format="json")
    assert r.status_code == 400 and "apart" in str(r.data)
    body["strategy_params"] = {**P, "lower_price": 10}
    assert c.post("/api/v1/bots/", body, format="json").status_code == 400
    body["strategy_params"] = P
    r = c.post("/api/v1/bots/", body, format="json")
    assert r.status_code == 201 and r.data["grid"] == {"active": False}
