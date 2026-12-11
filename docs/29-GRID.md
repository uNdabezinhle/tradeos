# Grid trading bot

For sideways markets. The range is cut into `levels` intervals. Each time the price **falls through** a line the bot buys one slot (budget ÷ levels), and it sells **that lot** when the price reaches the next line up. Each round trip earns about one grid spacing minus fees.

| Param | Default | Notes |
|---|---|---|
| `levels` | 10 | 3–100 intervals |
| `range_pct` | 8 | Range = ±% around the price when the grid starts (used when no absolute bounds are set) |
| `lower_price` / `upper_price` | 0 | Absolute bounds; set both or neither |
| `geometric` | 0 | 1 = equal % gaps instead of equal price gaps |

- **Budget** = allocation × `max_position_pct`. The *Range Grid* preset uses 100%, a 12% stop-loss and 20% max drawdown.
- Validation: lines must be at least 2× the venue's round-trip cost apart (for example, 0.4% on Binance spot).
- **Starting:** nothing is bought on the first tick; lots are bought only as the price falls through lines. Below the range it stops buying and holds; above it everything has been sold.
- **Risk:** the bot's stop-loss / take-profit close the whole position on the normal engine path, and the grid restarts empty. The drawdown limit and the account risk guard block grid buys but never sells. Changing the grid's params re-anchors it on the current price.
- **One action per closed candle.** Buys and sells are deterministic orders (`grid-buy` / `grid-sell` client order IDs), so a repeated tick can't double-fill.
- **State** (lots per line, reference price, round trips) lives in `Bot.strategy_state` and is shown as `bot.grid` in the API and as a ladder on the bot page.
- **Backtests** use the same `step()` function (fills at the candle close), so the optimizer works with grids too. It reports `grid_cycles` and `grid_spacing_pct`.
