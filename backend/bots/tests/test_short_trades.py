"""Two-way trading: shorts, leverage, flips, funding, analytics, validation."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from bots.analytics import round_trips
from bots.backtest import run_backtest
from bots.engine import liquidate_bot_sync, run_tick_sync
from bots.models import Bot, Position, Trade
from bots.risk import Intent, RiskContext, RiskManager, Signal, decide, flip_after_exit
from bots.strategies import Candle, get_strategy
from brokers.base import Candle as VenueCandle
from brokers.base import Quote
from brokers.paper import PaperBroker
from brokers.registry import build_adapter
from wallet.services import allocate_to_bot, seed_cash

User = get_user_model()
D = Decimal
risk = RiskManager()


def ctx(qty="0", entry="0", mark="100", lev="1", sl="5", tp=None, alloc="1000"):
    return RiskContext(
        allocation=D(alloc), cash=D(alloc), position_quantity=D(qty), average_entry=D(entry),
        mark_price=D(mark), peak_equity=D(alloc), equity=D(alloc),
        max_position_pct=D("50"), stop_loss_pct=D(sl) if sl else None,
        take_profit_pct=D(tp) if tp else None, max_drawdown_pct=D("20"), leverage=D(lev),
    )


# ------------------------------------------------------------------ risk layer
def test_short_stop_loss_fires_when_price_rises():
    d = risk.forced_exit(ctx(qty="-1", entry="100", mark="106"))
    assert d.intent == Intent.EXIT_SHORT and d.override and "Stop-loss" in d.reason


def test_short_take_profit_fires_when_price_falls():
    d = risk.forced_exit(ctx(qty="-1", entry="100", mark="90", tp="8"))
    assert d.intent == Intent.EXIT_SHORT and "Take-profit" in d.reason


def test_liquidation_guard_beats_stop_loss_at_high_leverage():
    # 5x liquidates near -20%; guard at 80% of that = -16%. Stop at 50% is too loose.
    d = risk.forced_exit(ctx(qty="1", entry="100", mark="83", lev="5", sl="50"))
    assert d.intent == Intent.EXIT_LONG and d.reason.startswith("Liquidation guard")


def test_short_entry_sized_with_leverage():
    d = risk.check_entry(ctx(lev="3"), Signal(Intent.ENTER_SHORT, reason="x"))
    assert d.allowed and d.intent == Intent.ENTER_SHORT
    assert d.size_pct == D("1.5")  # 50% cap x 3


def test_cannot_short_while_long_or_cover_without_short():
    assert not risk.check_entry(ctx(qty="1", entry="100"), Signal(Intent.ENTER_SHORT)).allowed
    assert not risk.check_entry(ctx(), Signal(Intent.EXIT_SHORT)).allowed


def test_decide_long_only_unchanged():
    d = decide(risk, ctx(), Signal(Intent.EXIT_LONG, reason="bear"), None, False)
    assert d.allowed is False and d.reason == "No position to exit"


def test_decide_opens_short_on_bearish_vote_when_allowed():
    d = decide(risk, ctx(), Signal(Intent.EXIT_LONG, reason="bear"),
               Signal(Intent.ENTER_SHORT, reason="bear"), True)
    assert d.allowed and d.intent == Intent.ENTER_SHORT


def test_decide_always_lets_an_open_short_be_covered():
    d = decide(risk, ctx(qty="-1", entry="100", mark="99"), Signal(Intent.ENTER_LONG),
               Signal(Intent.EXIT_SHORT, reason="bull"), False)
    assert d.intent == Intent.EXIT_SHORT


def test_flip_rules():
    bear_short = Signal(Intent.ENTER_SHORT)
    assert flip_after_exit(Intent.EXIT_LONG, Signal(Intent.EXIT_LONG), bear_short, True)
    assert not flip_after_exit(Intent.EXIT_LONG, Signal(Intent.EXIT_LONG), bear_short, False)
    assert flip_after_exit(Intent.EXIT_SHORT, Signal(Intent.ENTER_LONG), None, True)


# ------------------------------------------------------------------ strategies
def _candles(closes):
    return [Candle(D(c), D(c), D(c), D(c), D(1), 1_700_000_000 + i * 3600)
            for i, c in enumerate(closes)]


def test_sma_short_mirrors_crossover():
    s = get_strategy("sma_crossover")
    p = {"fast_period": 2, "slow_period": 3}
    bear = _candles([10, 10, 10, 9])  # fast drops below slow
    assert s.evaluate_short(bear, p).intent == Intent.ENTER_SHORT
    bull = _candles([10, 10, 10, 11])
    assert s.evaluate_short(bull, p).intent == Intent.EXIT_SHORT


def test_donchian_and_bollinger_short_rules():
    don = get_strategy("donchian_breakout")
    p = {"entry_period": 3, "exit_period": 2}
    assert don.evaluate_short(_candles([10, 11, 10, 11, 8]), p).intent == Intent.ENTER_SHORT
    assert don.evaluate_short(_candles([10, 11, 10, 11, 12]), p).intent == Intent.EXIT_SHORT
    bol = get_strategy("bollinger_mean_reversion")
    bp = {"period": 5, "num_std": 1.0}
    assert bol.evaluate_short(_candles([10, 10, 10, 10, 14]), bp).intent == Intent.ENTER_SHORT


def test_dca_never_shorts():
    s = get_strategy("dca_accumulate")
    assert not s.supports_short
    assert s.evaluate_short(_candles([1] * 50), {}).intent == Intent.HOLD


# ------------------------------------------------------------------ backtest
def _trend(start, step, n):
    out = []
    for i in range(n):
        p = D(start) + D(step) * i
        out.append(VenueCandle(open=p, high=p, low=p, close=p, volume=D(1), ts=1_700_000_000 + i * 3600))
    return out


def _zigzag_down(n=120):
    """Falling market with bounces so crossovers happen in both directions."""
    import math
    return [VenueCandle(open=p, high=p, low=p, close=p, volume=D(1), ts=1_700_000_000 + i * 3600)
            for i, p in enumerate(D(str(round(1000 - i * 3 + 25 * math.sin(i / 4), 4)))
                                  for i in range(n))]


def test_backtest_shorts_profit_in_a_falling_market():
    candles = _zigzag_down()
    common = dict(strategy_key="sma_crossover", strategy_params={"fast_period": 3, "slow_period": 8},
                  symbol="BTC/USDT", candles=candles, allocation=D("10000"),
                  max_position_pct=D("50"), stop_loss_pct=D("10"), max_drawdown_pct=D("90"))
    long_only = run_backtest(**common)
    two_way = run_backtest(**common, allow_short=True)
    assert two_way.metrics["short_entries"] > 0
    assert D(two_way.metrics["total_return_pct"]) > D(long_only.metrics["total_return_pct"])


def test_backtest_funding_charges_longs():
    candles = _trend(100, 0, 50)
    sig = Signal(Intent.ENTER_LONG, reason="in")
    with patch("bots.strategies.SmaCrossoverStrategy.evaluate", return_value=sig):
        r = run_backtest(strategy_key="sma_crossover", strategy_params={}, symbol="X/USDT",
                         candles=candles, allocation=D("1000"), stop_loss_pct=D("5"),
                         funding_rate_8h=D("0.001"))
    assert D(r.metrics["funding_paid"]) > 0


def test_backtest_long_only_results_unchanged_by_default():
    from bots.backtest import generate_synthetic_candles
    candles = generate_synthetic_candles(n=300)
    a = run_backtest(strategy_key="sma_crossover", strategy_params={"fast_period": 10, "slow_period": 30},
                     symbol="BTC/USDT", candles=candles, allocation=D("10000"))
    assert a.metrics["short_entries"] == 0 and a.metrics["allow_short"] is False


# ------------------------------------------------------------------ engine
class _Strat:
    supports_short = True
    display_name = "fake"

    def __init__(self, long_sig, short_sig):
        self.long_sig, self.short_sig = long_sig, short_sig

    def evaluate(self, candles, params):
        return self.long_sig

    def evaluate_short(self, candles, params):
        return self.short_sig


@pytest.fixture
def short_bot(db):
    user = User.objects.create_user(email="short@example.co.za", password="SecurePass1234!")
    seed_cash(user, D("10000"), reference="seed-short")
    bot = Bot.objects.create(
        owner=user, name="Short bot", venue="paper", symbol="BTC/USDT", interval="1h",
        strategy_key="sma_crossover", strategy_params={"fast_period": 5, "slow_period": 20},
        allocation=D("0"), max_position_pct=D("50"), stop_loss_pct=D("10"),
        max_drawdown_pct=D("90"), execution_mode=Bot.ExecutionMode.SHADOW,
        status=Bot.Status.RUNNING, allow_short=True,
    )
    allocate_to_bot(user, bot, D("5000"))
    bot.refresh_from_db()
    return bot


def _tick(bot, long_sig, short_sig, broker=None):
    broker = broker or PaperBroker()
    with patch("bots.engine.get_strategy", return_value=_Strat(long_sig, short_sig)), \
            patch("bots.engine._build_adapter_for_bot", return_value=broker):
        return run_tick_sync(bot.id)


@pytest.mark.django_db
def test_engine_opens_and_covers_a_short(short_bot):
    r = _tick(short_bot, Signal(Intent.EXIT_LONG, reason="bear"),
              Signal(Intent.ENTER_SHORT, reason="bear"))
    assert r["fill"]["side"] == "sell" and r["intent"] == "enter_short"
    pos = Position.objects.get(bot=short_bot)
    assert pos.quantity < 0 and pos.average_entry > 0

    broker = PaperBroker()
    broker.set_quote(Quote(symbol="BTC/USDT", bid=D("80999"), ask=D("81001"), ts=0))  # price fell
    short_bot.refresh_from_db()
    r = _tick(short_bot, Signal(Intent.HOLD), Signal(Intent.EXIT_SHORT, reason="bull"), broker)
    assert r["fill"]["side"] == "buy"
    pos.refresh_from_db()
    assert pos.quantity == 0 and pos.realised_pnl > 0  # short profited from the drop


@pytest.mark.django_db
def test_engine_flips_long_to_short_in_one_tick(short_bot):
    _tick(short_bot, Signal(Intent.ENTER_LONG, reason="bull"), Signal(Intent.EXIT_SHORT))
    assert Position.objects.get(bot=short_bot).quantity > 0
    short_bot.refresh_from_db()
    r = _tick(short_bot, Signal(Intent.EXIT_LONG, reason="bear cross"),
              Signal(Intent.ENTER_SHORT, reason="bear cross"))
    assert [f["intent"] for f in r["fills"]] == ["exit_long", "enter_short"]
    assert Position.objects.get(bot=short_bot).quantity < 0


@pytest.mark.django_db
def test_long_only_bot_never_shorts(short_bot):
    short_bot.allow_short = False
    short_bot.save()
    r = _tick(short_bot, Signal(Intent.EXIT_LONG, reason="bear"), Signal(Intent.ENTER_SHORT))
    assert r["allowed"] is False and "fill" not in r
    assert Position.objects.filter(bot=short_bot, quantity__lt=0).count() == 0


@pytest.mark.django_db
def test_liquidate_buys_back_a_short(short_bot):
    Position.objects.create(bot=short_bot, symbol="BTC/USDT", quantity=D("-0.01"),
                            average_entry=D("90000"))
    with patch("bots.engine._build_adapter_for_bot", return_value=PaperBroker()):
        r = liquidate_bot_sync(short_bot.id)
    assert r["liquidated"] is True
    assert Position.objects.get(bot=short_bot).quantity == 0
    assert Trade.objects.filter(bot=short_bot, side="buy").exists()


@pytest.mark.django_db
def test_funding_accrues_on_open_futures_position(short_bot):
    class FundingBroker(PaperBroker):
        async def get_funding_rate(self, symbol):
            return D("0.0001")

    Position.objects.create(bot=short_bot, symbol="BTC/USDT", quantity=D("-0.01"),
                            average_entry=D("90000"))
    Bot.objects.filter(pk=short_bot.pk).update(last_tick_at=timezone.now() - timedelta(hours=8))
    short_bot.refresh_from_db()
    r = _tick(short_bot, Signal(Intent.HOLD), Signal(Intent.HOLD), FundingBroker())
    pos = Position.objects.get(bot=short_bot)
    # short receives 0.01% of ~900 notional over 8h
    assert D(r["funding"]) > 0 and pos.funding_pnl > 0


# ------------------------------------------------------------------ analytics
@pytest.mark.django_db
def test_round_trips_score_shorts(short_bot):
    t0 = timezone.now()
    for i, (side, price) in enumerate([("sell", "100"), ("buy", "90")]):
        Trade.objects.create(bot=short_bot, symbol="BTC/USDT", side=side, quantity=D("1"),
                             price=D(price), fee=D("0"), client_order_id=f"rt-{i}",
                             signal_reason="t", execution_mode="shadow",
                             executed_at=t0 + timedelta(minutes=i))
    trades = list(Trade.objects.filter(bot=short_bot).order_by("executed_at"))
    trips, _ = round_trips(trades, shorts=True)
    assert len(trips) == 1 and trips[0].pnl == D("10") and trips[0].direction == "short"
    assert round_trips(trades, shorts=False)[0] == []  # long-only reading ignores it


# ------------------------------------------------------------------ API + venues
@pytest.fixture
def client(db):
    from billing.models import get_or_create_subscription

    user = User.objects.create_user(email="shortapi@example.co.za", password="SecurePass1234!")
    sub = get_or_create_subscription(user)
    sub.tier = "trader"
    sub.save()
    c = APIClient()
    c.force_authenticate(user)
    return c


def _create(client, **kw):
    body = {"name": "s", "venue": "binance_futures", "symbol": "BTC/USDT",
            "strategy_key": "sma_crossover", "strategy_params": {"fast_period": 5, "slow_period": 20},
            "stop_loss_pct": "5", **kw}
    return client.post("/api/v1/bots/", body, format="json")


def test_futures_short_bot_with_leverage_created(client):
    r = _create(client, allow_short=True, leverage="3")
    assert r.status_code == 201, r.data
    assert r.data["allow_short"] is True and r.data["leverage"] == "3.00"


@pytest.mark.parametrize("kw,field", [
    ({"venue": "binance", "allow_short": True}, "allow_short"),
    ({"allow_short": True, "strategy_key": "dca_accumulate", "strategy_params": {}}, "allow_short"),
    ({"leverage": "10"}, "leverage"),
    ({"venue": "paper", "leverage": "2"}, "leverage"),
    ({"allow_short": True, "leverage": "5", "stop_loss_pct": "20"}, "stop_loss_pct"),
])
def test_two_way_validation(client, kw, field):
    r = _create(client, **kw)
    assert r.status_code == 400 and field in r.data, r.data


def test_futures_venue_wiring():
    a = build_adapter("binance_futures", "shadow")
    assert a._data.KLINES_PATH == "/fapi/v1/klines"
    assert hasattr(a, "get_funding_rate")
    asyncio.run(a.aclose())


def test_live_futures_builds_signed_adapter(settings):
    settings.LIVE_TRADING_ENABLED = True
    settings.LEGAL_LIVE_APPROVED = True
    a = build_adapter("binance_futures", "live", api_key="k", api_secret="s",
                      leverage=D("3"), stop_loss_pct=D("5"))
    assert a.venue == "binance_futures" and a.leverage == 3
    assert a.base_url.endswith("binancefuture.com")


def test_markets_lists_perps_and_inverse_etfs(client):
    with patch("bots.views._fetch_listed", return_value={"BTC/USDT"}):
        r = client.get("/api/v1/markets/?venue=binance_futures")
    assert r.data["supports_short"] is True and r.data["max_leverage"] == 5
    alp = client.get("/api/v1/markets/?venue=alpaca").data
    assert {"SH/USD", "PSQ/USD"} <= {m["symbol"] for m in alp["markets"]}
    assert alp["supports_short"] is False


class _LiveFuturesFake(PaperBroker):
    supports_reduce_only = True

    def __init__(self, venue_qty, close_fill):
        super().__init__()
        self.venue_qty, self.close_fill, self.orders = venue_qty, close_fill, []

    async def position_amount(self, symbol):
        return self.venue_qty

    async def last_close_fill(self, symbol, local_qty):
        return self.close_fill

    async def place_order(self, **kw):
        self.orders.append(kw)
        return await super().place_order(**{k: v for k, v in kw.items() if k != "reduce_only"})


@pytest.mark.django_db
def test_live_tick_books_an_exchange_stop_before_deciding(short_bot):
    from brokers.base import OrderResult, OrderSide

    Bot.objects.filter(pk=short_bot.pk).update(execution_mode=Bot.ExecutionMode.LIVE)
    short_bot.refresh_from_db()
    Position.objects.create(bot=short_bot, symbol="BTC/USDT", quantity=D("-0.01"),
                            average_entry=D("90000"))
    stop = OrderResult(client_order_id="exchange-close-9", venue_order_id="9", symbol="BTC/USDT",
                       side=OrderSide.BUY, quantity=D("0.01"), price=D("94500"), fee=D("0.4"),
                       fee_asset="USDT", status="filled")
    fake = _LiveFuturesFake(D("0"), stop)
    # The strategy still says "cover": without the sync this would BUY and open a long.
    _tick(short_bot, Signal(Intent.HOLD), Signal(Intent.EXIT_SHORT, reason="bull"), fake)
    pos = Position.objects.get(bot=short_bot)
    assert pos.quantity == 0 and pos.realised_pnl < 0  # stopped out at a loss
    assert Trade.objects.filter(bot=short_bot, client_order_id="exchange-close-9").exists()
    assert fake.orders == []


@pytest.mark.django_db
def test_live_tick_stops_bot_when_close_cannot_be_found(short_bot):
    Bot.objects.filter(pk=short_bot.pk).update(execution_mode=Bot.ExecutionMode.LIVE)
    short_bot.refresh_from_db()
    Position.objects.create(bot=short_bot, symbol="BTC/USDT", quantity=D("-0.01"),
                            average_entry=D("90000"))
    r = _tick(short_bot, Signal(Intent.HOLD), Signal(Intent.HOLD), _LiveFuturesFake(D("0"), None))
    short_bot.refresh_from_db()
    assert r["error"] == "position_mismatch" and short_bot.status == Bot.Status.ERROR


@pytest.mark.django_db
def test_live_exits_are_sent_reduce_only(short_bot):
    Bot.objects.filter(pk=short_bot.pk).update(execution_mode=Bot.ExecutionMode.LIVE)
    short_bot.refresh_from_db()
    Position.objects.create(bot=short_bot, symbol="BTC/USDT", quantity=D("-0.01"),
                            average_entry=D("90000"))
    fake = _LiveFuturesFake(D("-0.01"), None)
    _tick(short_bot, Signal(Intent.HOLD), Signal(Intent.EXIT_SHORT, reason="bull"), fake)
    assert fake.orders and fake.orders[0]["reduce_only"] is True
