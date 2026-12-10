# Scalping

Bots on **1m** or **5m** candles are treated as scalpers.

## What's different
- **Between-candle exits:** `bots.tasks.fast_risk_checks` runs every 10 seconds (Celery beat). For each running scalper with an open position, `risk_check_bot`, which shares the tick lock, checks stop-loss, take-profit, the liquidation guard and max hold on the **live price** and closes the position if one fires (`bots.engine.run_risk_check_sync`). Strategy entries still wait for a closed candle.
- **Max hold** (`Bot.max_hold_minutes`, 1–1440): a position open that long is closed with a "Time exit" whatever its P&L. `Position.opened_at` records when the position left flat. This works on any interval, and is checked in backtests too.
- **Costs come first:** scalping bots must have a stop-loss and a take-profit, and the take-profit must be at least **2× the venue's round-trip cost** (fees on both sides plus typical spread; `brokers.markets.ROUND_TRIP_COST_PCT`):

  | Venue | Round trip | Minimum take-profit |
  |---|---|---|
  | Binance spot / paper / Luno | ~0.20% | 0.40% |
  | Binance futures | ~0.10% | 0.20% |
  | Alpaca / IBKR | ~0.05% | 0.10% |
  | MetaTrader (FX/CFD) | ~0.03% | 0.06% |

  These are deliberately conservative estimates. Real fees depend on your fee tier and the broker's spread.
- **EMA Scalper strategy** (`ema_scalp`): trades crosses of the fast and slow EMAs (9/21). Long entries need RSI(7) inside a momentum band (50–75 by default), so the bot joins a move but skips one that's already overheated. Shorts use the mirrored band. It's built to exit mainly through TP/SL/max hold. The wizard picks it, with scalping defaults, when you choose 1m or 5m.

## Backtests
Choose a 1m or 5m candle interval. Synthetic series now scale their moves to the bar length, and timestamps follow the interval. Sub-dollar pairs keep their precision instead of being rounded up to 1. Scalping backtests use TP 0.6%, SL 0.4% and a max hold of 15 min (1m) or 60 min (5m). With "real history" on, recent Binance candles are used (up to 1,000 bars).

## Limits
- Exits react within about 10 seconds, plus order latency. That's fast for a bot, but not high-frequency trading.
- On live Binance futures, the exchange-side stop also protects between checks. Elsewhere, protection between checks comes only from the 10-second loop.
- The demo-first graduation checks still apply (≥20 completed trades, profit after fees, and so on). Scalpers reach 20 trades quickly, but still need 14 days in demo.
