from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from simplebot.bot import TradingBot
from simplebot.config import Settings
from simplebot.portfolio import PortfolioOptimizer
from simplebot.risk import RiskManager
from simplebot.sentiment import SentimentAnalyzer
from simplebot.strategies.base import Strategy
from simplebot.tracker import PerformanceTracker


def test_optimizer_weights_valid():
    rng = np.random.default_rng(1)
    rets = pd.DataFrame(rng.normal(0.0005, 0.01, (500, 4)), columns=list("ABCD"))
    opt = PortfolioOptimizer(max_weight=0.5)
    for result in (opt.max_sharpe(rets), opt.min_volatility(rets)):
        w = np.array(list(result["weights"].values()))
        assert w.sum() == pytest.approx(1, abs=1e-3)
        assert (w >= 0).all() and (w <= 0.5 + 1e-6).all()


def test_sentiment_merge_uses_previous_day():
    prices = pd.DataFrame({"close": [1.0, 2.0, 3.0]}, index=pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]))
    sent = pd.DataFrame({"compound": [0.5, -0.4]}, index=pd.to_datetime(["2024-01-02", "2024-01-03"]))
    merged = SentimentAnalyzer.merge(prices, sent)
    assert merged["sentiment"].tolist() == [0.0, 0.5, -0.4]


# ------------------------------------------------------------------ bot (fake broker)
class Always(Strategy):
    def __init__(self, value):
        self.value = value

    def generate_signals(self, data):
        out = data.copy()
        out["signal"] = self.value
        return out


class FakeClient:
    def __init__(self, positions=None, is_open=True, equity=10_000):
        self.positions = positions or []
        self.is_open = is_open
        self.equity = equity
        self.orders = []

    def get_clock(self):
        return SimpleNamespace(is_open=self.is_open, next_open="tomorrow")

    def get_account(self):
        return SimpleNamespace(equity=str(self.equity))

    def get_all_positions(self):
        return self.positions


def make_bot(tmp_path, strategy, client, monkeypatch):
    settings = Settings(symbols=["AAA"], log_dir=str(tmp_path))
    bot = TradingBot(strategy, RiskManager(), settings, dry_run=True,
                     tracker=PerformanceTracker(tmp_path), client=client)
    monkeypatch.setattr(bot, "target_for", lambda s: (strategy.value, 100.0))
    return bot


def test_bot_buys_when_long_and_flat(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, Always(1), FakeClient(), monkeypatch)
    bot.run_once()
    trades = pd.read_csv(tmp_path / "trades.csv")
    assert trades["side"].tolist() == ["buy"]
    assert trades["qty"].iloc[0] == 10  # 10 % cap of 10k at $100


def test_bot_closes_when_signal_flat(tmp_path, monkeypatch):
    pos = [SimpleNamespace(symbol="AAA", qty="5", market_value="500")]
    bot = make_bot(tmp_path, Always(0), FakeClient(positions=pos), monkeypatch)
    bot.run_once()
    assert pd.read_csv(tmp_path / "trades.csv")["side"].tolist() == ["sell"]


def test_bot_skips_when_market_closed(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, Always(1), FakeClient(is_open=False), monkeypatch)
    bot.run_once()
    assert not (tmp_path / "trades.csv").exists()


def test_bot_halts_new_buys_after_drawdown(tmp_path, monkeypatch):
    tracker = PerformanceTracker(tmp_path)
    tracker.update_equity(pd.Timestamp("2024-01-01"), 20_000)
    bot = make_bot(tmp_path, Always(1), FakeClient(equity=10_000), monkeypatch)
    bot.run_once()
    assert bot.halted
    assert not (tmp_path / "trades.csv").exists()


def test_live_requires_double_opt_in(tmp_path):
    settings = Settings(alpaca_api_key="k", alpaca_secret_key="s", alpaca_paper=False,
                        allow_live_trading=False, log_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="Refusing"):
        TradingBot(Always(1), RiskManager(), settings)
    assert not settings.live
