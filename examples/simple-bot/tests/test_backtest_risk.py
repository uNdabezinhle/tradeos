import numpy as np
import pandas as pd
import pytest

from simplebot.backtester import Backtester
from simplebot.metrics import max_drawdown, sharpe_ratio
from simplebot.risk import RiskManager
from simplebot.strategies.base import Strategy


class FixedSignal(Strategy):
    """Test double: replays a given signal list."""

    def __init__(self, signals):
        self.signals = signals

    def generate_signals(self, data):
        out = data.copy()
        out["signal"] = self.signals
        return out


def generous_risk(**kw):
    base = dict(max_position_size=1.0, max_total_position=1.0, risk_per_trade=1.0,
                stop_loss_pct=0.5, take_profit_pct=10.0, max_drawdown=0.99)
    return RiskManager(**(base | kw))


def test_position_size_respects_every_cap():
    rm = RiskManager(max_position_size=0.10, max_total_position=0.30, risk_per_trade=0.01, stop_loss_pct=0.02)
    # risk cap: 10000*0.01/(100*0.02)=50 ; position cap: 10 ; budget: 30
    assert rm.position_size(10_000, 100) == 10
    assert rm.position_size(10_000, 100, current_exposure=2_950) == 0
    assert rm.position_size(0, 100) == 0


def test_risk_validation():
    with pytest.raises(ValueError):
        RiskManager(max_drawdown=0)


def test_signal_executes_next_open_not_same_bar(ohlcv_factory):
    data = ohlcv_factory([100, 100, 110, 120, 120])
    data["open"] = [100, 101, 111, 121, 119]
    bt = Backtester(FixedSignal([1, 1, 1, 0, 0]), generous_risk(), commission=0, slippage=0)
    res = bt.run(data)
    t = res.trades[0]
    assert t.entry_date == data.index[1] and t.entry_price == 101
    assert t.exit_date == data.index[4] and t.exit_price == 119
    assert t.exit_reason == "signal"


def test_stop_loss_fills_at_stop_and_waits_for_reset(ohlcv_factory):
    data = ohlcv_factory([100, 100, 100, 100, 100, 100])
    data.loc[data.index[2], "low"] = 90  # drops through a 5 % stop
    bt = Backtester(FixedSignal([1, 1, 1, 1, 1, 1]), generous_risk(stop_loss_pct=0.05),
                    commission=0, slippage=0)
    res = bt.run(data)
    assert len(res.trades) == 1  # no immediate re-entry while the signal stays 1
    assert res.trades[0].exit_reason == "stop_loss"
    assert res.trades[0].exit_price == pytest.approx(95.0)


def test_gap_below_stop_fills_at_open(ohlcv_factory):
    data = ohlcv_factory([100, 100, 80, 80])
    data["open"] = [100, 100, 80, 80]
    bt = Backtester(FixedSignal([1, 1, 1, 1]), generous_risk(stop_loss_pct=0.05), commission=0, slippage=0)
    t = bt.run(data).trades[0]
    assert t.exit_reason == "stop_gap" and t.exit_price == 80


def test_drawdown_breaker_halts_trading(ohlcv_factory):
    closes = np.r_[np.full(5, 100.0), np.linspace(100, 50, 10), np.linspace(50, 100, 10)]
    data = ohlcv_factory(closes)
    bt = Backtester(FixedSignal([1] * len(closes)), generous_risk(max_drawdown=0.2),
                    commission=0, slippage=0)
    res = bt.run(data)
    assert res.metrics["halted_by_drawdown"] is True
    assert res.trades[-1].exit_reason == "max_drawdown"
    assert res.equity["shares"].iloc[-1] == 0


def test_costs_reduce_returns(random_walk):
    sig = ([0, 1] * 400)[: len(random_walk)]
    free = Backtester(FixedSignal(sig), generous_risk(), commission=0, slippage=0).run(random_walk)
    costly = Backtester(FixedSignal(sig), generous_risk(), commission=0.001, slippage=0.001).run(random_walk)
    assert costly.metrics["final_equity"] < free.metrics["final_equity"]


def test_equity_accounting_is_consistent(random_walk):
    from simplebot.strategies import SMAStrategy

    res = Backtester(SMAStrategy(10, 30)).run(random_walk)
    pnl = sum(t.pnl for t in res.trades)
    assert res.metrics["final_equity"] == pytest.approx(10_000 + pnl, abs=0.05)
    assert "buy_and_hold_return" in res.metrics


def test_metrics_basics():
    eq = pd.Series([100, 120, 90, 130], index=pd.bdate_range("2024-01-01", periods=4), dtype=float)
    assert max_drawdown(eq) == pytest.approx(0.25)
    assert sharpe_ratio(pd.Series([100.0, 100.0, 100.0])) == 0.0
