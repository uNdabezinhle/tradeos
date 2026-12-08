# 03 — Architecture

**Owner:** Eng lead · **Review:** per epic

## 1. Context

```
        ┌──────────────┐
        │   Trader     │
        └──────┬───────┘
               │ HTTPS / WSS
        ┌──────▼───────────────────────┐
        │        TRADΞOS               │
        │  Flutter · Django · Celery   │
        └──────┬───────────────────────┘
               │ REST / WebSocket
        ┌──────▼───────────────────────┐
        │  Venues: Binance, Alpaca,    │
        │  Luno, IBKR                  │
        └──────────────────────────────┘
```

Money never flows through TRADΞOS. The user's funds sit at the venue; we send
instructions and read state.

## 2. Containers

| Container | Technology | Responsibility | Scales on |
|---|---|---|---|
| Client | Flutter | UI, local state, WebSocket consumption | — |
| API | Django REST Framework | Auth, CRUD, validation | Request volume |
| Worker | Celery | Bot ticks, backtests | Bot count × tick frequency |
| Beat | Celery Beat | Fan-out scheduler | Singleton |
| Realtime | Django Channels | Push to connected clients | Concurrent sockets |
| Database | PostgreSQL | Ledger, bots, trades | Write volume |
| Cache/Broker | Redis | Task queue, locks, channel layer | Task throughput |

## 3. Components

```
api/          DRF serializers, viewsets       ← validation boundary
accounts/     User, TOTP, credential crypto
wallet/       Double-entry ledger
bots/
  models      Bot, Position, Trade, EquitySnapshot
  strategies  Pure functions: candles → Signal
  engine      Tick loop + RiskManager          ← the critical path
  tasks       Celery scheduling
brokers/
  base        BrokerAdapter contract           ← the extension point
  paper       Internal matching engine
  binance     Live venue
  registry    venue + mode → configured adapter
realtime/     Channels consumer, JWT middleware
```

### The two extension points

Everything variable in this system passes through one of two interfaces:

1. **`BrokerAdapter`** — a venue. Add a class, add a registry line.
2. **`Strategy`** — a trading rule. Add a class implementing `evaluate()`.

Nothing else should require touching the engine.

## 4. Critical path: one bot tick

```
Beat (60s)
  └→ dispatch_ticks: enumerate RUNNING bots
       └→ tick_bot(bot_id)                     [Celery, per-bot Redis lock]
            ├→ build_adapter(venue, mode)      → SIMULATED | SHADOW | LIVE
            ├→ adapter.get_candles()
            ├→ RiskManager.forced_exit()       → stop-loss / take-profit FIRST
            ├→ strategy.evaluate()             → pure, no side effects
            ├→ RiskManager.check_entry()       → can veto
            ├→ adapter.place_order()           → idempotent on client_order_id
            ├→ record fill + update position
            ├→ write EquitySnapshot
            └→ publish_tick() → Channels → client
```

**Ordering is deliberate.** Protective exits are evaluated *before* the strategy
gets a vote, and risk control sits between the strategy and the venue. A
strategy is never trusted to police itself.

---

## 5. Architecture Decision Records

### ADR-001 — Double-entry ledger with derived balances

**Status:** Accepted
**Context:** Balances that are stored can drift from their transaction history
through partial failures, race conditions, or bugs. Reconciling a drifted
balance after the fact is often impossible.
**Decision:** No balance columns anywhere. Every movement is a balanced
transaction; balances are always `SUM(amount)` over entries.
**Consequences:** Balance reads cost an aggregation — mitigated by indexes and,
if needed later, materialised snapshots that can always be rebuilt. In exchange,
a discrepancy becomes a provable bug rather than an unreproducible mystery.

### ADR-002 — Three execution modes as a first-class enum

**Status:** Accepted
**Context:** Users need to validate strategies without risk, and we need
backtests to behave identically to live. Maintaining separate paper and live
code paths guarantees they diverge.
**Decision:** `SIMULATED | SHADOW | LIVE` resolved at adapter construction.
SHADOW wraps a live adapter for data with the paper engine for fills.
**Consequences:** One code path for all three. Shadow results are directly
comparable to live because only the fill source differs.

### ADR-003 — Risk control outside the strategy

**Status:** Accepted
**Context:** A strategy is user-configurable and may be buggy or adversarial.
**Decision:** `RiskManager` runs between evaluation and submission. Stop-loss
and take-profit override the strategy entirely.
**Consequences:** Strategies stay pure and testable. Risk logic is centralised
and gets the highest coverage requirement in the codebase.

### ADR-004 — Deterministic client order IDs

**Status:** Accepted
**Context:** Celery is at-least-once. A network timeout followed by a retry
could double-fill.
**Decision:** `client_order_id = hash(bot_id, intent, candle_timestamp)`.
Venues de-duplicate on it; the paper engine does the same.
**Consequences:** Retries are safe. A bot cannot enter twice within one candle,
which is also correct behaviour.

### ADR-005 — Decimal server-side, no floats on money

**Status:** Accepted
**Context:** Float arithmetic accumulates error. In a ledger this is fatal.
**Decision:** `Decimal` everywhere server-side. Decimals serialised to JSON as
strings so a float round-trip cannot lose precision.
**Consequences:** Client parses strings to double for display only — acceptable
because the client never performs authoritative arithmetic.

### ADR-006 — No custody in Phase 1 and 2

**Status:** Accepted
**Context:** Holding client funds triggers licensing obligations that would
delay launch by quarters and require capital we do not have.
**Decision:** Funds stay in user-controlled venue sub-accounts. Our ledger
mirrors them. Schema supports custody without migration if that ever changes.
**Consequences:** Simpler regulatory posture, faster launch. Users must hold
their own venue accounts, which narrows the addressable market — accepted.

### ADR-007 — Thin WebSocket frames

**Status:** Accepted
**Context:** Pushing full state over a socket creates a second source of truth
that will eventually diverge from the API.
**Decision:** Frames say "something changed" (`{"type": "bot.tick", ...}`); the
client refetches over REST.
**Consequences:** Slightly more requests, one source of truth. The socket can
drop without the app becoming wrong — only less fresh.

**Amendment (live view):** tick frames now also carry the mark price, the
decision and any fill, and a client may subscribe to one of its bots for a
snapshot plus streaming public quotes. These are display data for charts; the
bot's state of record (position, trades, equity) is still read over REST.

### ADR-008 — Flutter for all three platforms

**Status:** Accepted
**Context:** Users check bots on a phone and configure them on a desktop.
Maintaining separate codebases at our team size is not viable.
**Decision:** Single Flutter codebase targeting iOS, Android, and Web.
**Consequences:** Web build is heavier than a native web app would be. Accepted
in exchange for one codebase.

### ADR-009 — Subscription only, no performance fees

**Status:** Accepted
**Context:** Performance fees likely constitute discretionary financial
services, requiring Category II FSP licensing. They also create a conflict:
we would earn more when users take more risk.
**Decision:** Subscription revenue only. No performance fees, no spread markup,
no payment for order flow.
**Consequences:** Revenue is uncorrelated with markets and with user outcomes.
Removes the commercial pressure that produces return guarantees.

### ADR-010 — Event loop per Celery task *(open — needs revision)*

**Status:** Accepted with known debt
**Context:** `tick_bot` calls `asyncio.run(run_tick(bot))`, creating a fresh
event loop and HTTP client per tick. No connection reuse; TLS handshake cost
on every tick.
**Decision:** Accepted for now — correct and simple at current scale.
**Revisit at:** ~500 concurrent bots. Options: a persistent loop per worker
process with a shared client pool, or moving the engine to a long-lived async
service consuming from Redis directly.

---

## 6. Quality attribute scenarios

| Attribute | Scenario | Response |
|---|---|---|
| Reliability | Worker dies mid-tick | Lock expires by TTL; next beat re-dispatches; idempotency prevents duplicate fill |
| Reliability | Venue returns 500 | Wrapped in `BrokerError(retryable=True)`; Celery retries with backoff; bot marked ERROR after 3 |
| Security | Database is exfiltrated | Venue credentials are ciphertext; key lives in environment/KMS, not in the dump |
| Security | Access token is stolen | 30-minute lifetime; TOTP required for live-mode changes |
| Performance | 5,000 bots on 1h candles | ~5,000 ticks/hour ≈ 1.4/s; single worker node sufficient; scales horizontally by bot ID |
| Correctness | Two ticks race for one bot | Redis lock; second is skipped, not queued |
