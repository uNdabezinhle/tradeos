# Default indicator configurations (presets)

There are five ready-made setups. Each pairs a strategy's indicator settings with a candle interval and risk limits that suit it. Choose one in the bot wizard (step 1) or on the backtest screen. Every value stays editable afterwards, and bots created from a preset still start on the demo wallet.

| Preset | Strategy & indicators | Candles | Stop / Target / Max hold | Shorts | Risk |
|---|---|---|---|---|---|
| **Trend Follower** | SMA crossover 50 / 200 | 4h | 8% / — / — | no | low |
| **Breakout Momentum** | Donchian breakout 20 / 10 | 1h | 4% / — / — | yes | medium |
| **RSI Dip Buyer** | RSI(14), buy ≤ 30, sell ≥ 70 | 1h | 5% / 6% / — | yes | medium |
| **Bollinger Bounce** | Bollinger 20 periods, 2σ | 15m | 2% / 3% / 8 h | yes | medium |
| **EMA Scalper** | EMA 9 / 21 + RSI(7) band 50–75 | 1m | 0.4% / 0.6% / 15 min | yes | high |

Position cap 20–25% of allocation; max drawdown 10–15%. "Shorts" only takes effect on venues that support them (Binance futures, MetaTrader, paper).

## API
- `GET /api/v1/presets/` lists the presets, with a summary, what each is best for, what to watch out for, and its strategy name.
- `POST /api/v1/bots/` with `"preset": "<key>"` fills in strategy, parameters, interval and risk. Any field you also send wins; for example, `"preset": "trend_follower", "interval": "1d"`.

Defined in `backend/bots/presets.py`. Each preset is tested to validate, backtest, and create a bot on paper and on Binance futures (`bots/tests/test_presets.py`).
