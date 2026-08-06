# 01 — Software Requirements Specification

**Owner:** Product · **Review:** per epic · **Status:** draft

## 1. Scope

TRADΞOS is subscription software for configuring, validating, and executing
automated trading strategies across multiple broker venues. This SRS covers
Phase 1 (shadow-only launch) and Phase 2 (live trading, billing) from the
roadmap in DOCUMENT.md §7.

**Out of scope:** custody of client funds, copy-trading, strategy marketplace,
proprietary signal generation.

## 2. Actors

| Actor | Description |
|---|---|
| **Trader** | End user. Configures bots, allocates capital, monitors performance. |
| **Bot** | Autonomous process executing one strategy on one symbol at one venue. |
| **Venue** | External broker (Binance, Alpaca, Luno, IBKR) or the internal paper engine. |
| **Engine** | Celery worker evaluating bots on schedule. |
| **Admin** | Internal operator. Support, incident response. No trading authority over user accounts. |

## 3. Functional requirements

### 3.1 Identity and access

| ID | Requirement | Priority |
|---|---|---|
| FR-001 | System MUST allow registration with email and password. Password minimum 12 characters, validated against common-password lists. | Must |
| FR-002 | System MUST issue short-lived JWT access tokens (30 min) with rotating refresh tokens (14 days). | Must |
| FR-003 | System MUST support TOTP two-factor enrolment and verification. | Must |
| FR-004 | System MUST require TOTP verification at login for any account with `totp_enabled`. | Must |
| FR-005 | System MUST NOT confirm whether an email address exists on failed login. | Must |
| FR-006 | System MUST rate-limit anonymous endpoints to 20 requests/minute. | Must |
| FR-007 | System SHOULD require TOTP to be enabled before live trading can be activated. | Should |

### 3.2 Wallet and capital

| ID | Requirement | Priority |
|---|---|---|
| FR-010 | System MUST maintain a double-entry ledger. Every transaction MUST sum to zero across its legs. | Must |
| FR-011 | System MUST derive all balances by aggregation. No stored balance columns. | Must |
| FR-012 | System MUST create a cash account for every user at registration. | Must |
| FR-013 | System MUST allow allocation of capital from wallet to bot, recorded as a ledger transaction. | Must |
| FR-014 | System MUST reject allocation exceeding available balance. | Must |
| FR-015 | Ledger writes MUST be idempotent on a caller-supplied reference key. | Must |
| FR-016 | System MUST NOT hold, receive, or transmit client funds in Phase 1 or 2. | Must |
| FR-017 | System SHOULD allow de-allocation of capital from a stopped bot back to the wallet. | Should |

### 3.3 Bot configuration

| ID | Requirement | Priority |
|---|---|---|
| FR-020 | User MUST be able to create a bot specifying strategy, parameters, venue, symbol, interval, allocation, and risk limits. | Must |
| FR-021 | System MUST expose a machine-readable parameter schema per strategy so the client can render forms without hardcoding. | Must |
| FR-022 | System MUST validate strategy parameters server-side (e.g. fast period < slow period). | Must |
| FR-023 | System MUST default new bots to SHADOW execution mode. | Must |
| FR-024 | System MUST reject creation of a LIVE bot without an explicit `acknowledge_live_risk` flag. | Must |
| FR-025 | System MUST reject starting a bot with zero allocation. | Must |
| FR-026 | User MUST be able to start, pause, stop, and liquidate a bot. | Must |
| FR-027 | Liquidation MUST close the entire position at market and stop the bot. | Must |

### 3.4 Execution

| ID | Requirement | Priority |
|---|---|---|
| FR-030 | Engine MUST support three execution modes: SIMULATED, SHADOW, LIVE, as defined in DOCUMENT.md §3. | Must |
| FR-031 | Engine MUST evaluate each bot once per its configured candle interval. | Must |
| FR-032 | Order submission MUST be idempotent on a deterministic client order ID derived from bot, intent, and candle timestamp. | Must |
| FR-033 | Engine MUST NOT allow two concurrent ticks for the same bot. | Must |
| FR-034 | Engine MUST record every fill as an immutable trade row including the signal reason that caused it. | Must |
| FR-035 | Engine MUST write an equity snapshot after every tick. | Must |
| FR-036 | Engine MUST record and surface the reason when risk control blocks an order. | Must |
| FR-037 | Paper fills MUST cross the spread and apply size-dependent slippage and realistic fees. Fills at mid price are prohibited. | Must |
| FR-038 | Engine MUST enforce venue trading rules (min quantity, step size, min notional) before submission. | Must |

### 3.5 Risk control

| ID | Requirement | Priority |
|---|---|---|
| FR-040 | Risk control MUST execute between strategy evaluation and order submission. A strategy MUST NOT be able to bypass it. | Must |
| FR-041 | System MUST cap capital deployed per entry at a configured percentage of allocation. | Must |
| FR-042 | Stop-loss and take-profit MUST override the strategy's signal when triggered. | Must |
| FR-043 | System MUST block new entries when drawdown from peak equity exceeds the configured limit. | Must |
| FR-044 | Full exits MUST NOT leave a residual position below the venue minimum quantity. | Must |
| FR-045 | System SHOULD size entries against expected fill price, not quoted price, so slippage cannot breach the cap. | Should |

### 3.6 Venue integration

| ID | Requirement | Priority |
|---|---|---|
| FR-050 | Every venue MUST be implemented behind the `BrokerAdapter` contract. Engine code MUST NOT import a concrete adapter. | Must |
| FR-051 | Adapters MUST NOT raise vendor exceptions. All failures wrapped in `BrokerError`. | Must |
| FR-052 | Venue API credentials MUST be encrypted at rest with a key held outside the database. | Must |
| FR-053 | System MUST reject live order placement using a credential marked read-only, with an actionable error. | Must |
| FR-054 | System MUST NOT return decrypted credentials in any API response or log. | Must |
| FR-055 | System SHOULD display a credential hint (last 4 characters) without decryption. | Should |

### 3.7 Reporting and client

| ID | Requirement | Priority |
|---|---|---|
| FR-060 | Client MUST display portfolio equity, per-bot equity, and return percentage. | Must |
| FR-061 | Client MUST label every bot and every performance figure with its execution mode. | Must |
| FR-062 | Client MUST display the trade log with the signal reason for each fill. | Must |
| FR-063 | Client MUST receive live updates over WebSocket without polling. | Must |
| FR-064 | Client MUST surface bot errors and risk rejections to the user. | Must |
| FR-065 | System SHOULD support CSV export of trade history (paid tiers). | Should |

### 3.8 Backtesting (Phase 1 exit criterion)

| ID | Requirement | Priority |
|---|---|---|
| FR-070 | System MUST allow running a strategy over historical candles without placing orders. | Must |
| FR-071 | Backtest MUST use the identical strategy code path as live evaluation. | Must |
| FR-072 | Backtest MUST use the identical fill model as shadow mode. | Must |
| FR-073 | Backtest MUST report total return, Sharpe ratio, maximum drawdown, win rate, and trade count. | Must |
| FR-074 | Backtest results MUST be labelled as simulated and MUST NOT be presented as expected future performance. | Must |

### 3.9 Subscription (Phase 2)

| ID | Requirement | Priority |
|---|---|---|
| FR-080 | System MUST enforce tier limits on bot count, venues, and history depth. | Must |
| FR-081 | System MUST support ZAR billing via Paystack and international billing via Stripe. | Must |
| FR-082 | System MUST NOT charge performance fees or take a share of trading profit. | Must |
| FR-083 | On downgrade or lapse, running bots exceeding the new tier limit MUST be paused, not deleted. | Must |

## 4. Non-functional requirements

### 4.1 Performance

| ID | Requirement | Target |
|---|---|---|
| NFR-001 | API response time, 95th percentile | < 300 ms |
| NFR-002 | Bot tick end-to-end latency (schedule → fill recorded) | < 3 s |
| NFR-003 | WebSocket delivery latency after tick | < 1 s |
| NFR-004 | Concurrent running bots per worker node | ≥ 500 |
| NFR-005 | Cold app launch to dashboard rendered | < 2.5 s |

### 4.2 Reliability

| ID | Requirement | Target |
|---|---|---|
| NFR-010 | API availability | 99.5% monthly |
| NFR-011 | Missed bot ticks | < 0.1% |
| NFR-012 | Duplicate order rate | 0 — enforced by idempotency, verified by test |
| NFR-013 | Ledger imbalance incidents | 0 — any occurrence is a Sev-1 |
| NFR-014 | Recovery time objective after total failure | < 4 h |
| NFR-015 | Recovery point objective | < 15 min |

### 4.3 Security

See document 06. Summarised targets:

| ID | Requirement |
|---|---|
| NFR-020 | All traffic over TLS 1.2+. HSTS enabled with 1-year max-age. |
| NFR-021 | Credentials encrypted at rest; encryption key never stored in the database. |
| NFR-022 | No secrets, tokens, or credentials in application logs. |
| NFR-023 | Dependency vulnerability scan on every CI run; no known criticals in main. |

### 4.4 Usability and accessibility

| ID | Requirement |
|---|---|
| NFR-030 | P&L direction MUST NOT be encoded by red/green alone (deuteranopia affects ~8% of men). |
| NFR-031 | All numeric data MUST render in tabular figures so columns align. |
| NFR-032 | Animation MUST be suppressed under `prefers-reduced-motion`. |
| NFR-033 | Text contrast MUST meet WCAG 2.1 AA (4.5:1 body, 3:1 large). |
| NFR-034 | Every destructive action MUST require confirmation stating what cannot be undone. |

### 4.5 Maintainability

| ID | Requirement |
|---|---|
| NFR-040 | Adding a venue MUST require only a new adapter class and one registry line. |
| NFR-041 | Adding a strategy MUST require only a new class implementing `Strategy`. |
| NFR-042 | Risk engine test coverage MUST be ≥ 90% (see document 07). |
| NFR-043 | All monetary values MUST use `Decimal` server-side. Float arithmetic on money is prohibited. |

## 5. Constraints

- **C-01** No custody of client funds in Phase 1 or 2 (regulatory).
- **C-02** No guaranteed, projected, or implied return claims anywhere in product, marketing, or documentation.
- **C-03** SA-first: ZAR pricing, Africa/Johannesburg timezone default, POPIA compliance.
- **C-04** Single Flutter codebase for iOS, Android, and Web.

## 6. Assumptions

- Users hold their own venue accounts and can generate API keys.
- Venue APIs remain broadly stable; breaking changes are handled per-adapter.
- Market data is sourced from venues under their existing terms; no separate data licence in Phase 1.
