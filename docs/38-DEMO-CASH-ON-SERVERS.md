# Demo cash on deployed servers

Demo cash is a bookkeeping credit (USDT in the wallet ledger) so people can try
bots without real money. It used to work only with `DEBUG=True`.

## Switch

| Setting | Default | Meaning |
|---|---|---|
| `DEMO_CASH_ENABLED` | False (True in `deploy/ec2` compose) | Allow seeding when `DEBUG=False` |
| `DEMO_CASH_MAX_SEED` | 10000 | Largest single top-up (USDT) |
| `DEMO_CASH_MAX_BALANCE` | 100000 | Seeding stops once free cash would pass this |

DEBUG keeps the old behaviour (up to 1,000,000 per top-up, no balance cap).

## Safety

The same ledger feeds withdrawals, pools and live order sizing, so demo cash
switches itself **off** whenever any of these is on:

- live wallet funding (`wallet.funding.mode() == "live"`)
- `POOLS_LIVE_ENABLED`
- `LIVE_TRADING_ENABLED`

Seeded cash is never withdrawable: in live funding mode a withdrawal is refused
(`code: demo_cash`) if it would dip into the total ever seeded to that account.

Before switching any real-money flag on, decide what to do with existing demo
balances (they stay in users' ledgers; they just can't be withdrawn).

## API

- `GET /api/v1/wallet/seed/` → `{enabled, reason, max_seed, max_balance, disclaimer}`
- `POST /api/v1/wallet/seed/ {"amount": "10000"}`
- `GET /api/v1/ops/health/` now includes `demo_cash_enabled`.

The Wallet screen greys out the button and shows the reason when it's off.
