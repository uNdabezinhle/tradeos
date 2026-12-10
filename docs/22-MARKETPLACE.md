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
- Status starts `accrued`. See **Settlement** below for how it gets paid.
- `GET /api/v1/marketplace/earnings/` is the creator's view: per-listing copies, live copies, accrued and settled amounts, platform fees.
- `GET /api/v1/marketplace/my-copies/` is the subscriber's view: rate, commission owed, and an estimate for demo copies.

## Settlement

Commission is paid from the copier's TRADΞOS wallet cash (USDT) through the double-entry ledger, one balanced transaction per charge (reference `commission:<charge id>`, so it can never be paid twice):

| Leg | Amount |
|---|---|
| Copier's cash | − commission |
| Creator's cash | + commission × (100 − platform share)% |
| Platform fee revenue (`marketplace`) | + commission × platform share% |

- **When:** every 6 hours (`marketplace.tasks.settle_commissions`), or straight away with `POST /api/v1/marketplace/settle/` ("Pay now" in the app).
- **Order:** oldest charge first. If the wallet can't cover a charge it stays `accrued`, the attempt and the reason are recorded, and later charges wait behind it. The endpoint answers `402` with the shortfall.
- **Overdue:** charges left unpaid longer than `MARKETPLACE_GRACE_DAYS` (default 7) block copying another bot and promoting a copy to live. Running copies keep trading, so no open position is ever abandoned because of a bill.
- **Waiving:** the creator can forgive an unpaid charge with `POST /api/v1/marketplace/charges/<id>/waive/`. Nothing moves on the ledger.
- `GET /api/v1/marketplace/my-copies/` now also returns `total_owed`, `overdue`, `grace_days` and the unpaid charges.

Live copies trade on the copier's own exchange account, so the platform can't take commission from there. The wallet is the only place it's collected from. Paying in or out with real money (Paystack/Stripe, `BILLING_ENABLED`) is still a separate step.

## Compliance note
Charging other people a share of trading profits for a strategy can fall under financial-services rules (in South Africa, FSCA licensing for advice or discretionary management). Live copying is already behind `LEGAL_LIVE_APPROVED`. Get legal sign-off before enabling paid live copies.
