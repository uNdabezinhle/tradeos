"""Default indicator configurations ("presets") for new bots and backtests.

Each preset bundles a strategy's indicator settings with the candle interval
and risk limits that suit it, so a user can start from a sensible, tested
setup instead of tuning everything by hand. Every field can still be edited
in the wizard. Presets never change execution mode: bots start on the demo
wallet like any other (bots/graduation.py).
"""

from __future__ import annotations

from typing import Any

PRESETS: list[dict[str, Any]] = [
    {
        "key": "trend_follower",
        "name": "Trend Follower",
        "style": "Swing · trend",
        "risk_level": "low",
        "summary": "Rides long trends: buys when the 50-period average rises above the "
                   "200-period average on 4-hour candles, exits when it falls back.",
        "best_for": "Strong trending markets (BTC, ETH, gold, indices). Few trades, long holds.",
        "watch_out": "Gives back gains in sideways markets and reacts late to reversals.",
        "strategy_key": "sma_crossover",
        "strategy_params": {"fast_period": 50, "slow_period": 200},
        "interval": "4h",
        "risk": {"max_position_pct": "25", "stop_loss_pct": "8", "take_profit_pct": None,
                 "max_drawdown_pct": "15", "max_hold_minutes": None},
        "allow_short": False,
    },
    {
        "key": "breakout_momentum",
        "name": "Breakout Momentum",
        "style": "Swing · momentum",
        "risk_level": "medium",
        "summary": "Donchian channel breakout: enters when price breaks the 20-candle high, "
                   "exits on a break of the 10-candle low (1-hour candles).",
        "best_for": "Markets starting a strong move after a quiet range.",
        "watch_out": "False breakouts cause several small losses in a row.",
        "strategy_key": "donchian_breakout",
        "strategy_params": {"entry_period": 20, "exit_period": 10},
        "interval": "1h",
        "risk": {"max_position_pct": "25", "stop_loss_pct": "4", "take_profit_pct": None,
                 "max_drawdown_pct": "15", "max_hold_minutes": None},
        "allow_short": True,
    },
    {
        "key": "rsi_reversion",
        "name": "RSI Dip Buyer",
        "style": "Swing · mean reversion",
        "risk_level": "medium",
        "summary": "Buys when RSI(14) drops to 30 or below (oversold) and sells when it "
                   "reaches 70 (overbought), on 1-hour candles.",
        "best_for": "Range-bound markets that swing around an average.",
        "watch_out": "Keeps buying into a real crash; the stop-loss matters here.",
        "strategy_key": "rsi_mean_reversion",
        "strategy_params": {"period": 14, "oversold": 30, "overbought": 70},
        "interval": "1h",
        "risk": {"max_position_pct": "20", "stop_loss_pct": "5", "take_profit_pct": "6",
                 "max_drawdown_pct": "15", "max_hold_minutes": None},
        "allow_short": True,
    },
    {
        "key": "bollinger_bounce",
        "name": "Bollinger Bounce",
        "style": "Intraday · mean reversion",
        "risk_level": "medium",
        "summary": "Buys a close below the lower Bollinger band (20 periods, 2 standard "
                   "deviations) and exits back at the middle band, on 15-minute candles.",
        "best_for": "Liquid pairs with steady intraday swings (majors, EUR/USD, gold).",
        "watch_out": "In a strong trend, price can ride the band for a long time.",
        "strategy_key": "bollinger_mean_reversion",
        "strategy_params": {"period": 20, "num_std": 2.0},
        "interval": "15m",
        "risk": {"max_position_pct": "20", "stop_loss_pct": "2", "take_profit_pct": "3",
                 "max_drawdown_pct": "12", "max_hold_minutes": 480},
        "allow_short": True,
    },
    {
        "key": "ema_scalper",
        "name": "EMA Scalper",
        "style": "Scalping",
        "risk_level": "high",
        "summary": "Trades EMA 9/21 crosses on 1-minute candles when RSI(7) shows momentum "
                   "that isn't overheated. Small target, tight stop, closes within 15 minutes.",
        "best_for": "Very liquid, low-fee markets (Binance futures, MetaTrader majors).",
        "watch_out": "Fees and spread decide the result; needs the cheapest venue you have.",
        "strategy_key": "ema_scalp",
        "strategy_params": {"fast_period": 9, "slow_period": 21, "rsi_period": 7,
                            "rsi_long_min": 50.0, "rsi_long_max": 75.0},
        "interval": "1m",
        "risk": {"max_position_pct": "20", "stop_loss_pct": "0.4", "take_profit_pct": "0.6",
                 "max_drawdown_pct": "10", "max_hold_minutes": 15},
        "allow_short": True,
    },
    {
        "key": "range_grid",
        "name": "Range Grid",
        "style": "Grid · sideways",
        "risk_level": "medium",
        "summary": "Ten grid lines across ±8% of the starting price: buys each time the "
                   "price falls through a line and sells that lot one line higher.",
        "best_for": "Choppy, sideways markets that keep bouncing inside a range.",
        "watch_out": "A strong trend down leaves it holding every lot; the 12% stop-loss "
                     "closes it out. A trend up sells everything early.",
        "strategy_key": "grid",
        "strategy_params": {"levels": 10, "range_pct": 8.0, "lower_price": 0.0,
                            "upper_price": 0.0, "geometric": 0},
        "interval": "1h",
        "risk": {"max_position_pct": "100", "stop_loss_pct": "12", "take_profit_pct": None,
                 "max_drawdown_pct": "20", "max_hold_minutes": None},
        "allow_short": False,
    },
]

PRESETS_BY_KEY = {p["key"]: p for p in PRESETS}


def bot_fields(key: str) -> dict[str, Any]:
    """Bot-create fields for a preset (strategy, params, interval, risk)."""
    p = PRESETS_BY_KEY[key]
    fields = {
        "strategy_key": p["strategy_key"],
        "strategy_params": dict(p["strategy_params"]),
        "interval": p["interval"],
        **{k: v for k, v in p["risk"].items()},
    }
    return fields


def list_presets() -> list[dict[str, Any]]:
    from bots.strategies import get_strategy

    out = []
    for p in PRESETS:
        out.append({**p, "strategy_name": get_strategy(p["strategy_key"]).display_name})
    return out
