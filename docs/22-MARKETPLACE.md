# Bot marketplace

Creators share a bot's **setup** (strategy, indicator settings, market, interval, risk limits). Other users copy it into their own account and pay the creator a commission they set. API keys, wallets and money are never shared.

## Listing a bot
- `POST /api/v1/marketplace/listings/` takes `{bot_id, title, description, commission_pct, reveal_params}`.
- **Track record is verified:** buyers see return, drawdown, trade count, win rate, profit factor and history length, computed from the bot's own trades and equity snapshots. It's labelled *demo* or *live*. Creators can't type in numbers.
- **Minimum history:** `MARKETPLACE_MIN_DAYS` (default 7) and `MARKETPLACE_MIN_TRADES` (default 10) completed trades.
- **Commission:** 0% up to `MARKETPLACE_MAX_COMMISSION_PCT` (default 50%) of profits.
- **Private strategies** (`reveal_params=false`, the default): copiers run the strategy but can't see or change its indicator settings, duplicate it, or relist it. Signal reasons in their trade history, CSV export and live view are redacted ("SMA(7)" becomes "SMA"); prices, P&L and stop and target levels stay visible.
- `PATCH` changes the title, description, commission (**new copies only**), visibility, or `status` (`published`/`unlisted`). Unlisting hides the listing; existing copies keep running.
- Creators appear by first name, or as an anonymous "Trader xxxxxx". Emails are never shown.

## Copying
- `POST /api/v1/marketplace/listings/{id}/copy/` takes `{name?, allocation?}` and creates the subscriber's own bot on the **demo wallet**. It goes through the normal graduation before any live trading.
- The commission rate is **locked** on the copy at copy time.

## Commission
- Charged only on **live** copies, on realised profit (after fees and funding) **above the copy's high-water mark**. Losses must be recovered before anything is charged again, and the same profit is never charged twice. On promotion the mark is set to the demo P&L, so demo gains are never charged.
- Each charge is a `CommissionCharge` with `profit_base`, `rate_pct`, `commission`, `platform_fee` (`MARKETPLACE_PLATFORM_SHARE_PCT`, default 20% of the commission) and `creator_amount`.
- Status starts `accrued`. Collecting from subscribers and paying creators is **not automated yet**: it plugs into billing (`BILLING_ENABLED`).
- `GET /api/v1/marketplace/earnings/` is the creator's view: per-listing copies, live copies, accrued and settled amounts, platform fees.
- `GET /api/v1/marketplace/my-copies/` is the subscriber's view: rate, commission owed, and an estimate for demo copies.

## Compliance note
Charging other people a share of trading profits for a strategy can fall under financial-services rules (in South Africa, FSCA licensing for advice or discretionary management). Live copying is already behind `LEGAL_LIVE_APPROVED`. Get legal sign-off before enabling paid live copies.
