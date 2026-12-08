# 02 — Product Backlog

**Owner:** Product Owner · **Review:** per sprint

Estimates in story points (Fibonacci). Velocity assumption: 20 pts/sprint for a
two-person team on two-week sprints.

## Epic map

| Epic | Goal | Points | Phase |
|---|---|---|---|
| E1 | Foundation — repo, CI, environments | 21 | 1 |
| E2 | Identity — auth, TOTP, sessions | 26 | 1 |
| E3 | Wallet — ledger, allocation | 21 | 1 |
| E4 | Bot lifecycle — CRUD, controls | 24 | 1 |
| E5 | Execution engine — ticks, fills, risk | 42 | 1 |
| E6 | Backtesting | 26 | 1 |
| E7 | Client app | 47 | 1 |
| E8 | Live trading | 34 | 2 |
| E9 | Additional venues | 29 | 2 |
| E10 | Subscription and billing | 34 | 2 |
| E11 | Observability | 18 | 2 |

**Phase 1 total: 207 pts ≈ 10 sprints.** Phase 2: 115 pts ≈ 6 sprints.

---

## E1 — Foundation

**E1-01** · 5 pts · *As an engineer, I want CI to run tests and linting on every
PR so broken code cannot reach main.*
- GitHub Actions runs pytest, ruff, and `flutter analyze`
- Pipeline fails on any test failure or lint error
- Runs in under 5 minutes

**E1-02** · 8 pts · *As an engineer, I want staging and production environments
so I can verify a release before users see it.*
- Both environments provisioned via docker-compose / IaC
- Staging uses venue sandbox endpoints exclusively
- Secrets injected from environment, never committed
- Production `DEBUG=False` enforced by a startup check that refuses to boot otherwise

**E1-03** · 5 pts · *As an engineer, I want database migrations committed so
schema changes are reproducible.*
- Migrations for accounts, wallet, bots
- `makemigrations --check` runs in CI and fails on drift

**E1-04** · 3 pts · *As an engineer, I want dependency vulnerability scanning.*
- `pip-audit` and `flutter pub outdated` in CI
- Build fails on a known critical

---

## E2 — Identity

**E2-01** · 5 pts · *As a trader, I want to register with email and password.*
- Password ≥ 12 chars, validated against common-password list
- Cash account auto-created on registration (FR-012)
- Duplicate email returns 400 without confirming account existence

**E2-02** · 5 pts · *As a trader, I want to sign in and stay signed in.*
- JWT access 30 min, refresh 14 days with rotation
- Failed login returns a generic message (FR-005)
- Anonymous rate limit 20/min (FR-006)

**E2-03** · 8 pts · *As a trader, I want two-factor authentication so a stolen
password alone cannot reach my account.*
- TOTP enrolment returns a provisioning URI for QR display
- Confirmation requires a valid code before `totp_enabled` is set
- Login requires a code once enabled
- Recovery codes issued at enrolment *(spike: recovery flow design)*

**E2-04** · 3 pts · *As a trader, I want my session to refresh silently so I am
not logged out mid-task.*
- Client retries once on 401 after refresh
- Second failure clears the session and routes to login

**E2-05** · 5 pts · *As a trader, I want to store venue API keys securely.*
- Keys encrypted with Fernet; key from environment (FR-052)
- Response shows only last 4 chars (FR-055)
- Decrypted values never logged (FR-054)

---

## E3 — Wallet

**E3-01** · 8 pts · *As the system, I need a double-entry ledger so balances can
never silently drift.*
- Transactions reject unless legs sum to zero (FR-010)
- Balances derived, never stored (FR-011)
- Idempotent on reference key (FR-015)
- **Test: 1,000 randomised transactions leave the ledger balanced**

**E3-02** · 5 pts · *As a trader, I want to allocate capital to a bot.*
- Rejects amounts exceeding available balance (FR-014)
- Writes a balanced ALLOCATION transaction
- Bot allocation increases atomically with the ledger write

**E3-03** · 5 pts · *As a trader, I want to withdraw capital from a stopped bot.*
- Only permitted when the bot holds no position
- Writes a DEALLOCATION transaction

**E3-04** · 3 pts · *As a trader, I want to see where my capital is deployed.*
- Wallet screen shows available, deployed, and per-bot breakdown

---

## E4 — Bot lifecycle

**E4-01** · 8 pts · *As a trader, I want to create a bot through a guided flow.*
- Four steps: strategy → market → risk → mode
- Execution mode is the **last** step (deliberate: risking money is the final conscious act)
- Parameter form generated from the server's schema (FR-021)
- Server validates parameters independently (FR-022)

**E4-02** · 3 pts · *As a trader, I want new bots to default to shadow mode.*
- Default is SHADOW (FR-023)
- LIVE requires `acknowledge_live_risk`; server rejects without it (FR-024)

**E4-03** · 5 pts · *As a trader, I want to start, pause, and stop a bot.*
- Start rejected with zero allocation (FR-025)
- Start triggers an immediate first tick rather than waiting for beat
- Pause takes effect before the next scheduled tick

**E4-04** · 5 pts · *As a trader, I want to close a position immediately.*
- Confirmation dialog stating the action cannot be undone (NFR-034)
- Sells the full position at market and stops the bot (FR-027)

**E4-05** · 3 pts · *As a trader, I want to edit a bot's risk limits without
recreating it.*
- Editable while paused; blocked while running

---

## E5 — Execution engine

**E5-01** · 8 pts · *As the system, I need a broker adapter contract so venues
are interchangeable.*
- Abstract interface: symbols, quote, candles, balances, place/cancel/get order
- Vendor exceptions wrapped in `BrokerError` (FR-051)
- Engine never imports a concrete adapter (FR-050)

**E5-02** · 8 pts · *As the system, I need a paper engine with a realistic fill
model so shadow results are not flattering lies.*
- Crosses the spread; buys at ask, sells at bid (FR-037)
- Square-root market impact scaled to order size
- Realistic taker fee by asset class
- **Test: a fill is never better than the quoted touch price**

**E5-03** · 5 pts · *As the system, I need Binance market data and signed
trading endpoints.*
- Public data complete; HMAC signing for private endpoints
- Testnet by default; production requires explicit configuration

**E5-04** · 8 pts · *As the system, I need risk control that a strategy cannot
bypass.*
- Runs between evaluation and submission (FR-040)
- Position cap, drawdown limit, stop-loss, take-profit
- Stop-loss and take-profit override the strategy signal (FR-042)
- Rejection reason recorded and surfaced (FR-036)
- **Test coverage ≥ 90% — this is the code between a bug and someone's account**

**E5-05** · 5 pts · *As the system, I need order idempotency so a retry cannot
double-fill.*
- Client order ID derived from bot + intent + candle timestamp (FR-032)
- **Test: submitting the same request twice produces one fill**

**E5-06** · 5 pts · *As the system, I need per-bot tick locking.*
- Redis lock with TTL; overlapping tick is skipped, not queued (FR-033)

**E5-07** · 3 pts · *As the system, I need venue rule enforcement before
submission.*
- Min quantity, step size, min notional checked locally (FR-038)
- Full exits never leave sub-minimum dust (FR-044)

---

## E6 — Backtesting

**E6-01** · 8 pts · *As a trader, I want to test a strategy over history before
risking anything.*
- Runs the identical strategy code path as live (FR-071)
- Uses the identical fill model as shadow (FR-072)

**E6-02** · 8 pts · *As a trader, I want meaningful metrics, not just a total.*
- Total return, Sharpe, max drawdown, win rate, trade count, fees paid (FR-073)
- Equity curve returned for charting

**E6-03** · 5 pts · *As a trader, I want to compare parameter sets.*
- Grid over a parameter range, results ranked
- Warning displayed about overfitting to historical data

**E6-04** · 5 pts · *As the business, I need backtest output labelled as
simulated so it is never mistaken for a forecast.*
- Every result carries a SIMULATED label in API and UI (FR-074)
- No language implying expected future performance

**E6-05** · 5 pts · *As a trader, I want to know whether parameters chosen on
past data still work on data they never saw.*
- Walk-forward: rolling or anchored folds; params chosen in-sample (optional
  grid), run blind out-of-sample (`POST /api/v1/backtest/walk-forward/`)
- In-sample vs out-of-sample shown side by side, with a plain-language verdict
- Out-of-sample windows warm up on prior candles but never trade them

**E6-06** · 5 pts · *As a trader, I want to know whether my shadow bot is
behaving like its backtest.*
- `GET /api/v1/bots/{id}/drift/` replays the bot's strategy, params and risk
  settings over the same closed candles; compares return, trades and fills
- Lists likely causes (forming candles, missed ticks, worse fills, open
  position at window start); venues without history return 422

---

## E7 — Client app

**E7-01** · 5 pts · Design system — tokens, typography, tabular figures
**E7-02** · 5 pts · Login screen with conditional TOTP field
**E7-03** · 8 pts · Portfolio dashboard with live status rails
**E7-04** · 8 pts · Bot detail — equity curve, controls, trade log, indicators
**E7-05** · 13 pts · Four-step creation wizard
**E7-06** · 5 pts · Wallet screen with allocation breakdown
**E7-07** · 3 pts · WebSocket live feed with reconnection backoff

Each carries: mode labelling (FR-061), colourblind-safe P&L (NFR-030),
reduced-motion support (NFR-032), AA contrast (NFR-033).

---

## E8 — Live trading (Phase 2)

**E8-01** · 8 pts · Live mode gate — TOTP required, acknowledgement, server check
**E8-02** · 8 pts · Credential validation and health check before first live order
**E8-03** · 5 pts · Read-only key rejection with actionable error (FR-053)
**E8-04** · 8 pts · Reconciliation — detect divergence between our position and the venue's
**E8-05** · 5 pts · Kill switch — halt all live bots for a user or globally

> **Gate:** E8 does not start until legal review is complete (see doc 10).

---

## E9–E11 (Phase 2, summarised)

- **E9** Alpaca (8), Luno (8), IBKR (13) adapters
- **E10** Paystack (8), Stripe (8), tier enforcement (8), downgrade handling (5), invoicing (5)
- **E11** Structured logging (5), Sentry (3), metrics dashboard (5), alerting (5)

---

## Deferred — with reasons

| Item | Reason |
|---|---|
| MPC / custodial wallet | Months of work gated behind licensing we do not hold. Ledger already supports custody if that changes. |
| Copy-trading | Almost certainly converts us into a regulated financial services provider. |
| Strategy marketplace | Same as above, plus content moderation liability. |
| Proprietary "AI" strategies | We have no edge; claiming one contradicts DOCUMENT.md §2. |
| Social leaderboards | Ranking users by returns is a performance claim by proxy. |
