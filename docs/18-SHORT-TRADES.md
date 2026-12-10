# Short trades and leverage

Bots on a **futures** venue (`binance_futures`, USDⓈ-M perpetuals) or on **paper** can trade both directions: buy to profit from rises, sell short to profit from falls. Spot venues stay long-only, because a spot account can only sell what it owns.

## How a bot decides
Every strategy votes on the long side (`evaluate`). Strategies with `supports_short = True` also vote on the short side (`evaluate_short`):

| Strategy | Short entry | Cover |
|---|---|---|
| SMA crossover | fast crosses below slow | fast crosses above slow |
| RSI mean reversion | RSI ≥ overbought | RSI ≤ oversold |
| Donchian breakout | close below the N-bar low | close above the exit-period high |
| Bollinger mean reversion | close above the upper band | close back at the middle band |
| DCA accumulate | — (never shorts) | — |

`bots.risk.decide()` picks one action from the two votes given the current position. When a strategy exit lines up with an entry on the other side, `flip_after_exit()` lets the same tick open it. Without this, crossovers that fire once would exit a long and never open the short they called for. Long-only bots behave exactly as before.

## Risk
- Positions are signed: quantity < 0 is a short. PnL, equity, analytics round trips and liquidation all handle both signs.
- Stop-loss and take-profit apply to shorts with the direction flipped.
- **Leverage** (1–5x, futures only) scales the position cap. A **liquidation guard** force-exits once a position has lost 80% of the move that would liquidate it (100% ÷ leverage). The serializer requires a stop-loss tighter than that guard.
- **Funding:** shadow futures bots accrue the venue's current funding rate pro rata on every tick (longs pay and shorts receive when the rate is positive), shown as `Position.funding_pnl`. Futures backtests charge 0.01% per 8 hours by default.
- Fees: entry fees now count against realised PnL, in both the engine and backtests.

## Demo-first
Short and leveraged bots go through the same graduation as every bot, plus one more check: the liquidation guard never fired in demo. Their live probation limit is 3% (`live_max_drawdown_pct_leveraged`).

## Live futures (`brokers/binance_futures_live.py`)
Live futures trading uses signed USDⓈ-M endpoints, on testnet unless `BINANCE_TESTNET=False`.
- **Account setup:** the account must be in one-way position mode (hedge mode is refused with instructions). Each symbol is switched to **isolated** margin and set to the bot's leverage before its first order.
- **Exits are reduce-only** and capped at the open position, so an exit can never open the opposite side. The engine flags exits explicitly (`reduce_only=True`). If the exchange shows nothing to close, the order isn't sent.
- **Exchange-side stop:** after every entry, the bot's stop-loss is placed on Binance as `STOP_MARKET closePosition=true`, triggered on the mark price. The position is then protected between ticks; a 1h bot otherwise only checks once an hour. Stops are cancelled when the bot is flat.
- **Exchange closes:** on each live tick, if Binance shows the position closed (our stop, or a liquidation) but TRADΞOS still holds it, the engine books the closing trade from `userTrades` first. If that trade can't be found, the bot stops with status `error` for review.
- **Sizing and fees:** quantities round down to `stepSize`; orders below `minQty` or the minimum notional are refused before sending. Fees come from the order's own trades, with 0.05% as a fallback.
- **Reconciliation** compares the signed exchange position (`positionRisk`) with the local one.

## Inverse ETFs
For stock accounts without margin, the Alpaca and IBKR pair lists include inverse ETFs (SH, PSQ, DOG, RWM). They rise when their index falls, so a long-only bot can profit from drops. They drift away from the index over long holds.
