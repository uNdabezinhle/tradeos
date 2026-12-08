import numpy as np
import pandas as pd
import pytest

from simplebot.indicators import add_indicators, rsi, sma
from simplebot.strategies import MLStrategy, RSIStrategy, SMAStrategy, build_strategy


def test_sma_matches_manual_mean():
    s = pd.Series([1.0, 2, 3, 4, 5])
    out = sma(s, 3)
    assert out.isna().sum() == 2
    assert out.iloc[-1] == pytest.approx(4.0)


def test_rsi_bounds_and_extremes():
    up = pd.Series(np.arange(1, 50, dtype=float))
    assert rsi(up, 14).dropna().iloc[-1] == pytest.approx(100.0)
    down = pd.Series(np.arange(50, 1, -1, dtype=float))
    assert rsi(down, 14).dropna().iloc[-1] == pytest.approx(0.0)


def test_indicators_have_no_lookahead(random_walk):
    """Values up to row k must not change when later rows are removed."""
    full = add_indicators(random_walk)
    cut = add_indicators(random_walk.iloc[:300])
    cols = ["sma_20", "sma_50", "rsi_14", "macd", "bollinger_upper", "atr_14"]
    pd.testing.assert_frame_equal(full[cols].iloc[:300], cut[cols])


def test_sma_strategy_long_in_uptrend(ohlcv_factory):
    data = ohlcv_factory(np.linspace(100, 200, 120))
    sig = SMAStrategy(5, 20).generate_signals(data)
    assert sig["signal"].iloc[:19].eq(0).all()  # warm-up stays flat
    assert sig["signal"].iloc[-1] == 1


def test_sma_rejects_bad_windows():
    with pytest.raises(ValueError):
        SMAStrategy(50, 20)


def test_rsi_strategy_holds_between_entry_and_exit(ohlcv_factory):
    closes = np.r_[np.linspace(100, 60, 30), np.linspace(60, 130, 40)]
    sig = RSIStrategy(14, 30, 70).generate_signals(ohlcv_factory(closes))
    first_long = sig.index[sig["signal"] == 1][0]
    assert sig.loc[first_long, "rsi"] < 30
    # held until RSI went above 70, then flat
    assert sig["signal"].iloc[-1] == 0
    assert set(sig["signal"].unique()) <= {0, 1}


def test_registry():
    assert isinstance(build_strategy("sma"), SMAStrategy)
    with pytest.raises(ValueError):
        build_strategy("nope")


def test_ml_strategy_only_trades_out_of_sample(random_walk, tmp_path):
    strat = MLStrategy(model_path=tmp_path / "m.joblib", n_estimators=20, train_fraction=0.6)
    sig = strat.generate_signals(random_walk)
    assert strat.train_end is not None
    assert sig.loc[: strat.train_end, "signal"].eq(0).all()
    assert sig.loc[: strat.train_end, "proba_up"].isna().all()
    assert (tmp_path / "m.joblib").exists()
    # A saved model is reused, with the same train cut-off
    again = MLStrategy(model_path=tmp_path / "m.joblib")
    again.generate_signals(random_walk)
    assert again.train_end == strat.train_end


def test_ml_target_is_next_bar_direction(ohlcv_factory):
    data = ohlcv_factory([10, 11, 10, 12])
    target = MLStrategy.build_target(data)
    assert target.iloc[:3].tolist() == [1.0, 0.0, 1.0]
    assert np.isnan(target.iloc[3])
