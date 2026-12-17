# Monetisation: subscriptions, pay-as-you-go, paid marketplace, referrals

All payments use one Paystack business account owned by the TRADΞOS company.

## Switching payments on (server `.env`, then redeploy)

```
PAYSTACK_SECRET_KEY=sk_test_...     # test mode first
PAYSTACK_PUBLIC_KEY=pk_test_...
PAYSTACK_SANDBOX=True
```

Paystack dashboard → Developers → API configuration → webhook URL:
`https://tradeos.ndb.de5.net/api/v1/billing/webhooks/paystack/`.
For automatic renewals nothing else is needed (saved cards are charged with
`charge_authorization`). Since #44, every setting in `/opt/tradeos/.env` reaches the
api/worker/beat containers; safety pins in the compose files still win.

Mode (`billing.payments.mode()`):

| Mode | When | Effect |
|---|---|---|
| off | no Paystack key | nothing can be bought; new paywalls stay OFF |
| sandbox | `sk_test_` key or `PAYSTACK_SANDBOX` | full flow with test cards |
| live | `BILLING_ENABLED=True` + `sk_live_` key | real money (needs legal sign-off) |

## Subscriptions
Trader R299, Pro R899, Desk R3,500 a month; annual = 10 months. Paid periods last
30/365 days, renew automatically by charging the saved card a day before the end
(hourly job `billing.tasks.billing_daily`), and drop to the free plan 3 days after
the end if unpaid (bots over the free limits are paused, not deleted). Webhooks are
idempotent per reference and the amount must match the plan.

## Pay-as-you-go (`/api/v1/billing/catalog/`, `/purchases/`)
- Backtest credits: monthly free units by plan (Shadow 30, Trader 300, Pro 2,000,
  Desk unlimited). Costs: backtest 1, grid 5, optimizer 10, walk-forward 10. Packs:
  100 = R49, 500 = R199, 2,000 = R599. Rejected runs are refunded.
- Extra bot slot: R49 per 30 days, +1 bot (+1 live bot on plans with live trading).
- Fast bots (1m/5m): R99 per 30 days; included in Pro and Desk.
Paywalls only apply while payments are on (sandbox or live).

## Paid marketplace
Listing price types: free, one-off (R10–R10,000), monthly rent (30 days), profit
share (existing). Paid listings need the creator's payout account, a Paystack
**subaccount**: each sale is split at checkout and Paystack pays the creator
directly; TRADΞOS keeps `MARKETPLACE_PLATFORM_SHARE_PCT` (20%) and never holds
creator money. Copying a paid listing needs an active purchase; expired rent pauses
the copies. Reviews (1–5 stars) only from people who copied or bought.

## Exchange referrals
Set any of `BINANCE_REFERRAL_URL`, `LUNO_REFERRAL_URL`, `ALPACA_REFERRAL_URL`,
`METAAPI_REFERRAL_URL` (https only). They appear in Settings → Exchange API keys →
Add key, with a commission disclosure; clicks are counted (`ReferralClick`).

## Legal
Selling strategy setups for a fixed price or rent is a software sale; profit-share
copying and anything touching client funds needs legal review (FAIS/FSCA) before
`BILLING_ENABLED` goes on.
