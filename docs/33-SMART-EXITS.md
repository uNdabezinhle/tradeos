# Smarter exits

Three optional exits on any bot, alongside stop-loss, take-profit and max hold. They're set in the new-bot wizard (risk step → *Smarter exits*), through the bot API, or in backtests and the optimizer.

| Field | Effect |
|---|---|
| `trailing_stop_pct` (0.1–50) | Closes the position when price falls this far from its best level since entry (high for longs, low for shorts). The trail starts at the entry price, so at worst it acts like a plain stop |
| `breakeven_trigger_pct` (0.1–100) | Once profit reaches this %, the stop moves to the entry price: a return to entry closes the trade |
| `take_profit_ladder` | Up to 5 steps `[{"at_pct": 3, "sell_pct": 33}, …]`. Each step sells that % of the **opening** size once (adds count towards it); total ≤ 100% |

- **Check order:** liquidation guard → stop-loss → trailing stop → break-even → take-profit → ladder steps → time exit.
- **State:** each position keeps its best price and step progress (`Position.extreme_price`, `exit_state`) across restarts. A new position starts fresh.
- **Between candles:** bots using any of these are checked on the live price every ~10 s (the fast risk loop), not just at candle close.
- **Order IDs:** ladder sells get their own client order IDs (`…-tp<step>`), so a step and a full exit in the same candle can't collide.
- **Alerts:** trailing and break-even exits are sent as `risk_exit` alerts. Ladder steps count as take-profit.
- **Backtests:** `POST /backtest/` and `/backtest/optimize/` accept the same three fields, with the same rules (fills at the close).

Also in this release: backtest Sharpe is now annualised by the candles' real spacing (#32). It used to assume 1-hour bars.
