# 07 — Test Strategy

**Owner:** QA / Eng lead · **Review:** quarterly
**Current state: no test suite exists.** This document is the plan to fix that,
and the ordering is not arbitrary.

## 1. Principle

Test in order of what a failure costs. In this system that is unambiguous:

1. **Risk engine** — the only code between a bug and someone's real money
2. **Ledger** — a silent imbalance is unrecoverable
3. **Idempotency** — a duplicate fill is a real financial loss
4. **Fill model** — an optimistic fill teaches users a lie
5. Everything else

## 2. Coverage targets

| Component | Target | Rationale |
|---|---|---|
| `bots/engine.py` — RiskManager | **95%** | Highest-consequence code in the repo |
| `wallet/` — ledger | **95%** | Invariants must hold absolutely |
| `brokers/paper.py` | 90% | Fill realism is a product promise |
| `bots/strategies.py` | 90% | Pure functions — cheap to test thoroughly |
| `brokers/base.py` contract conformance | 100% of adapters | Shared suite every adapter must pass |
| `api/` | 80% | Validation boundary |
| Flutter widgets | 60% | Diminishing returns above this |

**CI gate:** coverage below target on the first three fails the build.

## 3. Test pyramid

### 3.1 Unit — fast, deterministic, no I/O

**Risk engine** (highest priority):
- Position cap blocks an entry that would exceed it
- Cap is evaluated on capital deployed at entry, not marked value — a position that appreciates past the cap is **not** a breach
- Stop-loss fires at exactly the threshold and overrides an ENTER signal
- Take-profit likewise
- Drawdown limit blocks new entries but does not force an exit
- A bot with zero allocation cannot enter

**Ledger:**
- Unbalanced legs are rejected
- Same reference key twice is a no-op returning the original transaction
- **Property test: 1,000 randomised transactions leave every account's derived balance equal to the sum of its entries**

**Fill model:**
- A buy never fills below the ask; a sell never above the bid
- Slippage increases monotonically with order size
- Fees are deducted from proceeds, not added to them
- **A full exit never leaves a residue below the venue minimum** (regression: this bug was found by the prototype)

**Strategies:**
- Warmup returns HOLD until enough candles exist
- Crossover fires exactly once per crossing, not on every subsequent bar
- **Crossover confidence is 1, not gap-derived** (regression: gap-derived confidence collapses to its floor because the averages are equal at a crossing — this silently halved every position size)
- RSI boundaries are inclusive/exclusive as specified

### 3.2 Contract — every adapter, one suite

A shared parametrised suite that every `BrokerAdapter` must pass, run against
venue sandboxes nightly:

- `get_symbols()` returns well-formed `SymbolSpec` objects
- `get_quote()` returns bid ≤ ask
- Symbol normalisation round-trips: `BASE/QUOTE` → venue form → back
- Vendor exceptions surface as `BrokerError`, never as vendor types
- `place_order()` with a repeated `client_order_id` returns the original order
- All returned monetary values are `Decimal`

This is what makes "adding a venue is one class" actually true rather than
aspirational.

### 3.3 Integration

- Full tick: candles → signal → risk → fill → position → snapshot → WS frame
- Concurrent tick attempts on one bot: exactly one executes
- Worker killed mid-tick: lock expires, next beat recovers, no duplicate fill
- Venue 500: retried with backoff, bot marked ERROR after 3 failures
- Allocation and bot start in one flow, verified against the ledger

### 3.4 End-to-end (Flutter integration tests)

- Register → enrol TOTP → login with code
- Create a shadow bot through all four wizard steps → appears on dashboard
- Attempt to create a LIVE bot without acknowledgement → server rejects
- Allocate capital → wallet and bot both reflect it
- Liquidate → confirmation required → position closes

### 3.5 Non-functional

| Type | Approach | Gate |
|---|---|---|
| Load | 5,000 bots on 1h candles, sustained 1h | Missed ticks < 0.1% |
| Soak | 72h continuous | No memory growth, no lock leaks |
| Security | `pip-audit`, `bandit`, secret scanning | No criticals |
| Accessibility | Contrast audit, screen-reader pass, reduced-motion | WCAG 2.1 AA |
| Colour vision | Deuteranopia/protanopia simulation on all P&L views | Direction readable without colour |

## 4. Test data

- **Deterministic markets:** seeded RNG produces reproducible candles. A failing
  test can always be replayed exactly.
- **Fixture regimes:** trending up, trending down, choppy, gap, flash crash.
  Every strategy is tested against all five — a strategy that only works in one
  regime should visibly fail in the others.
- **No production data in test environments.** Ever.

## 5. CI gates

| Stage | Runs on | Blocks merge |
|---|---|---|
| Lint (ruff, `flutter analyze`) | Every push | Yes |
| Unit tests + coverage | Every push | Yes |
| Migration drift check | Every push | Yes |
| Dependency audit | Every push | Yes, on critical |
| Integration tests | PR to main | Yes |
| Contract tests vs sandboxes | Nightly | Alerts, does not block |
| Load tests | Pre-release | Yes |

## 6. Definition of "tested" for a story

A story is not Done until:
1. Unit tests cover the happy path and every error branch
2. Any bug found during development has a regression test
3. Coverage targets for touched components still hold
4. Integration test added if the story crosses a boundary
5. Accessibility checked if the story touches UI

## 7. First sprint of testing — concrete backlog

| Order | Test | Why first |
|---|---|---|
| 1 | Risk engine suite | Highest consequence |
| 2 | Ledger property test | Unrecoverable if wrong |
| 3 | Idempotency: double submission → one fill | Direct financial loss |
| 4 | Fill model: never better than touch | Product promise |
| 5 | Dust regression | Known bug, already found once |
| 6 | Crossover confidence regression | Known bug, already found once |
