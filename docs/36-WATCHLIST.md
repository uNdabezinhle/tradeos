# Watchlist alerts

Price and indicator alerts on any listed pair (Binance, Luno, Alpaca, …) without running a bot. App: Alerts → 👁 icon.

- **Conditions** use the strategy builder's rule format (`bots/rules.py`): any indicator, comparison, cross, rising/falling, or a group with ALL/ANY. The app offers quick templates: price above/below/crosses, RSI(14) above/below, price crosses an EMA.
- **Checked on closed candles** of the chosen interval by a beat task every minute (`markets.tasks.run_watchlist`). Each venue/pair/interval is fetched once for everyone watching it, and each alert is evaluated once per new candle.
- **Firing:** one-off alerts (the default) switch off after firing. `repeat` alerts fire, then re-arm once the condition is false again, so a level that stays crossed doesn't spam. Alerts are `market` notifications (inbox, email, Telegram, push).
- **API:** `GET|POST /api/v1/watchlist/alerts/`, `PATCH|DELETE /api/v1/watchlist/alerts/<id>/`, `POST /api/v1/watchlist/check/` (evaluate now: current values and whether it's true). Up to 25 per user.
- Data errors (venue down, delisted pair) are stored on the alert and shown in the app.
