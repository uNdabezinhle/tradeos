# Luno vs Binance price gap (ZAR premium)

Bitcoin and Ether often trade at a different rand price on Luno than on Binance once Binance's USDT price is converted at Luno's USDT/ZAR rate. TRADΞOS records that gap every 5 minutes and alerts you when it moves.

```
premium = Luno ZAR mid ÷ (Binance USDT mid × Luno USDT/ZAR mid) − 1
```

- **Gross edges** use the prices you'd actually trade at: buy on Binance and sell on Luno (`Luno bid ÷ (Binance ask × USDT/ZAR ask)`), or the reverse. *After costs* subtracts `PREMIUM_ROUND_TRIP_COST_PCT` (default 1%) as a rough allowance for trading and withdrawal fees.
- **Not included:** transfer time (prices move while funds move), exchange limits, and SARB exchange-control allowances for moving rand offshore. The app says so and presents this as information, not advice.
- **Data:** public tickers only (Luno `XBTZAR`, `ETHZAR`, `USDTZAR`; Binance `BTCUSDT`, `ETHUSDT`), no keys. Beat task `markets.tasks.sample_premium` every 5 min; samples older than 90 days are pruned daily.
- **API:** `GET /api/v1/premium/?asset=BTC&hours=168` returns the current gap, gross and estimated net edges, range, average, the current percentile and a chart series. `GET|POST /api/v1/premium/alerts/` and `DELETE /api/v1/premium/alerts/<id>/` manage alerts (up to 10, e.g. "BTC premium rises above 3%"). An alert fires once, then re-arms when the gap crosses back.
- Alerts are a new `market` kind and go through the in-app inbox, email, Telegram and (when set up) push.
- **App:** Portfolio → ⇄ icon.

A demo-only bot that trades the gap could come next. The data here is what it would need.

## Demo gap bot

A **demo-only** bot that trades the gap with simulated rand: `POST /api/v1/premium/gap/bots/` (up to 5 per user). App: Luno vs Binance → *Demo bot*.

- **Cycle:** when the expected net edge (best gross edge − costs) is at least `min_edge_pct`, it buys `trade_size_zar` worth on the cheaper side. It then waits `transfer_minutes` while the coins move, and sells on the other side at the first 5-minute sample after arrival. Prices keep moving during transit, so a gap that closes in the meantime turns into a loss.
- **Costs:** `fee_pct` on each of three trades (the USDT/ZAR leg plus two coin trades) and `transfer_fee_zar` twice per cycle. Defaults: 0.1%, R50, 30 min, 0.5% minimum net edge, one cycle at a time.
- **Test on history:** `POST /api/v1/premium/gap/simulate/` replays the recorded samples (up to 90 days) with any settings, before you start a bot.
- Live demo bots step on every premium sample. No orders are ever placed.
