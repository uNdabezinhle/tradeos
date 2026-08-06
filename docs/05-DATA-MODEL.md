# 05 — Data Model

**Owner:** Backend · **Review:** per migration

## Entity relationships

```
User ──1:N─→ Account ──1:N─→ LedgerEntry ──N:1─→ LedgerTransaction
 │
 ├──1:N─→ VenueCredential   (ciphertext only)
 └──1:N─→ Bot
            ├──1:N─→ Position        (one per bot per symbol)
            ├──1:N─→ Trade           (immutable)
            └──1:N─→ EquitySnapshot
```

## Core tables

### `accounts_user`
UUID PK, email unique, `totp_enabled`, `live_trading_enabled`, `country`.
Email is the identifier — no username field.

### `accounts_venuecredential`
`ciphertext` (binary, Fernet), `key_hint` (last 4 chars, plaintext, for display
without decryption), `is_read_only`, `last_used_at`.
Unique on `(user, venue, label)`.

**The plaintext exists only inside the function that uses it.** Never returned
in a response, never logged, never cached.

### `wallet_account`
`type` ∈ {user_cash, bot_allocation, venue_settlement, fee_revenue, external},
`asset`, `label`. Unique on `(owner, type, asset, label)`.

**No balance column.** `balance` is a Python property aggregating entries.

### `wallet_ledgertransaction`
`kind`, `reference` (unique — the idempotency key), `memo`.
Every caller that touches money supplies a deterministic reference.

### `wallet_ledgerentry`
`transaction` FK, `account` FK, `amount` (Decimal 32,12), `asset`.
Positive credits the account, negative debits it.

### `bots_bot`
Configuration plus risk limits plus lifecycle state. `strategy_params` is JSONB.
`status` ∈ {draft, running, paused, stopped, error, liquidating}.

### `bots_position`
Unique on `(bot, symbol)`. `quantity`, `average_entry`, `realised_pnl`.

### `bots_trade`
Immutable. `client_order_id` unique — this is what makes retries safe.
`signal_reason` records why the fill happened.

### `bots_equitysnapshot`
Written after every tick. Drives the equity curve and drawdown calculations.

## Invariants

These are enforced in code and MUST be covered by tests. Violation of any is a
Sev-1 incident (see doc 12).

| # | Invariant | Enforced by |
|---|---|---|
| INV-1 | Every `LedgerTransaction`'s entries sum to exactly zero | `wallet.post()`, pre-commit check |
| INV-2 | No account balance is stored; all are derived | Schema — no column exists |
| INV-3 | `client_order_id` is globally unique | DB unique constraint |
| INV-4 | `Position.quantity ≥ 0` (no shorts in v1) | Engine, plus a check constraint |
| INV-5 | `equity == cash + quantity × mark` | Engine assertion, verified in tests |
| INV-6 | A `Trade` row is never updated or deleted | Application policy; no update path exists |
| INV-7 | Money columns are `Decimal`, never float | Schema; lint rule against float on money |

## Indexing

| Table | Index | Rationale |
|---|---|---|
| `wallet_ledgerentry` | `(account, created_at)` | Balance aggregation is the hottest read |
| `bots_trade` | `(bot, -executed_at)` | Trade log pagination |
| `bots_equitysnapshot` | `(bot, -taken_at)` | Curve retrieval and drawdown lookback |
| `bots_bot` | `(owner, status)` | Beat enumerates RUNNING bots every 60s |

## Retention

| Data | Retention | Basis |
|---|---|---|
| Ledger entries | Indefinite | Financial record; never deleted |
| Trades | Indefinite | Audit trail |
| Equity snapshots | 2 years, then downsample to daily | Volume control |
| Venue credentials | Until user deletes | POPIA — deleted on account closure |
| Access logs | 90 days, query strings scrubbed | Tokens ride in WS query strings |

## Migration policy

1. Migrations are committed; `makemigrations --check` runs in CI and fails on drift.
2. **Never** delete or repurpose a column carrying financial history.
3. Backfills run as idempotent management commands, not inside migrations.
4. Every migration is applied to staging and verified before production.
5. Expand-and-contract for breaking changes: add, backfill, switch reads, then remove in a later release.
