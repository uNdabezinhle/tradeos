# Wallet funding — add & withdraw real money

Users top up their TRADΞOS wallet in rand through Paystack and it's credited as USDT cash. They can withdraw USDT cash back to a South African bank account. The wallet is what pays marketplace commission (docs/22) and funds pool contributions (docs/23).

## Modes

| Mode | When | What happens |
|---|---|---|
| `off` | Live secret key, but not every switch below is on | Endpoints answer `403 funding_off` |
| `sandbox` | Paystack test key (`sk_test_…`), `PAYSTACK_SANDBOX=True`, or no key in DEBUG/tests | Paystack test mode (or mocks); no real money moves; every record is marked `sandbox` |
| `live` | `WALLET_FUNDING_ENABLED` + `BILLING_ENABLED` + `LEGAL_LIVE_APPROVED` + `sk_live_…` key | Real money |

Holding client money is regulated (FSCA / FAIS, and possibly a banking-law exemption). Keep `live` off until counsel signs off.

## Rates

ZAR per USDT is the mid of Luno's public `USDTZAR` ticker, cached for 60 s. If Luno can't be reached it uses `WALLET_USDT_ZAR_FALLBACK`; with neither, funding answers `503 fx_unavailable`. Deposits pay mid + `WALLET_FX_SPREAD_PCT` (default 1%) and withdrawals receive mid − spread, so a round trip never pays out more rand than came in. The rate is locked when the deposit or withdrawal is created.

## Deposits

1. `POST /api/v1/wallet/deposits/ {"amount_zar": "500"}` → `authorization_url` (Paystack checkout) plus a pending deposit with the USDT amount.
2. Paystack confirms by webhook (`charge.success` with `metadata.purpose = wallet_deposit`), or the app calls `POST /wallet/deposits/<reference>/verify/` after the redirect.
3. The paid amount and currency must match the quote exactly. A mismatch is marked `failed` for review and nothing is credited.
4. Ledger: `EXTERNAL(paystack) −usdt`, `user cash +usdt`. Idempotent; a webhook and a verify for the same payment credit once.

Pending deposits expire after 24 h (hourly task). Limits: `WALLET_MIN_DEPOSIT_ZAR` (100) to `WALLET_MAX_DEPOSIT_ZAR` (50 000).

## Bank accounts

`POST /wallet/payout-methods/ {account_name, account_number, bank_code}` registers a Paystack transfer recipient (`basa`, ZAR). Only the recipient code and the last four digits are stored. Banks come from `GET /wallet/banks/`. Remove one with `DELETE /wallet/payout-methods/<id>/`.

## Withdrawals

1. `POST /wallet/withdrawals/ {amount_usdt, payout_method_id}` moves the USDT straight into a hold account (`user cash −`, `HOLD +`). Checks: minimum `WALLET_MIN_WITHDRAWAL_USDT` (10), rolling 24 h cap `WALLET_MAX_WITHDRAWAL_USDT_PER_DAY` (5 000), free cash only (money in bots must be deallocated first), and no overdue marketplace commission.
2. Staff review it in Django admin (Wallet → Withdrawals → *Approve and send the Paystack transfer* / *Reject and return the funds*). Nobody can approve their own withdrawal.
3. Paystack's transfer webhook settles it: `transfer.success` → `paid` (`HOLD −`, `EXTERNAL +`); `transfer.failed`/`reversed` → `failed`, funds back to cash. A reversal after `paid` credits the user again.
4. The user can cancel while it's still `requested`.

Paystack transfers from the API must be enabled on the Paystack account, and OTP for transfers switched off, for approval to send money without a manual step.

## Settings

`WALLET_FUNDING_ENABLED`, `WALLET_FX_SPREAD_PCT`, `WALLET_USDT_ZAR_FALLBACK`, `WALLET_MIN_DEPOSIT_ZAR`, `WALLET_MAX_DEPOSIT_ZAR`, `WALLET_MIN_WITHDRAWAL_USDT`, `WALLET_MAX_WITHDRAWAL_USDT_PER_DAY`, plus the existing `PAYSTACK_SECRET_KEY` / `PAYSTACK_SANDBOX` / `BILLING_ENABLED` / `LEGAL_LIVE_APPROVED`.

The Paystack webhook URL is the existing `/api/v1/billing/webhooks/paystack/`; subscribe it to charge and transfer events.
