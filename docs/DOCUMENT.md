# TRADΞOS™ — Product & Commercial Document

**Version 2.0 · August 2026**
One wallet. Many bots. Many venues.

---

## 1. What TRADΞOS is

TRADΞOS is **subscription software for running and validating automated trading
strategies across multiple brokers**. A user connects their own venue accounts,
configures bots, and the platform executes, enforces risk limits, and reports.

Three things follow from that sentence, and they define the whole business:

1. **We sell tooling, not outcomes.** Revenue comes from subscriptions, not from
   user profits, not from performance fees, not from spread.
2. **We never hold client money.** Funds stay in venue sub-accounts the user
   controls. The platform holds a ledger that mirrors them.
3. **We never predict or promise returns.** The product's value is execution
   discipline and honest validation, not alpha.

---

## 2. The claim we will never make

**TRADΞOS does not and cannot guarantee returns.** This is not conservative
marketing. It is a structural constraint, and every person who works on this
product needs to understand why.

**It is mathematically false.** Any strategy that takes market risk has a
distribution of outcomes including loss. Our own prototype demonstrates it: over
a 1,500-bar simulation, the three seeded bots returned +8.1%, +3.2%, and −11.5%.
The losing bot is not a bug in the demo. It is the demo.

**It is the signature of investment fraud.** "Guaranteed returns" is the single
most reliable marker regulators and liquidators use to identify unlawful
schemes. South Africa has direct precedent in this exact product category:
Mirror Trading International marketed a guaranteed-return automated trading
operation, collected billions of rands, and collapsed into liquidation and
criminal proceedings.

**It is legally dangerous to the founders personally.** Representations about
guaranteed investment performance, made without the relevant FSCA
authorisation, attract regulatory and criminal exposure that does not stop at
the company. This is not a risk that can be insured away or buried in a
terms-of-service disclaimer.

### What we say instead

| Never say | Say instead |
|---|---|
| "Guaranteed returns" | "Guaranteed execution discipline" |
| "Profitable strategies" | "Strategies you can validate before risking money" |
| "Earn X% monthly" | "See exactly what your strategy would have done" |
| "Risk-free" | "Shadow mode — real prices, no money at risk" |
| "Our AI beats the market" | "Your rules, executed without hesitation or fatigue" |

The honest pitch is genuinely strong: *most retail traders lose money to
emotion, inconsistency, and untested ideas. TRADΞOS removes the first two and
makes the third measurable.* That is a real problem, honestly stated, and it
sells a subscription without requiring a single claim we cannot defend.

---

## 3. Architecture summary

| Layer | Technology | Role |
|---|---|---|
| Client | Flutter (iOS, Android, Web) | Single codebase, five screens |
| API | Django REST Framework | Auth, bots, wallet, strategies |
| Engine | Celery + Redis | One task per bot tick, per-bot locks |
| Realtime | Django Channels | Live equity and fill push |
| Data | PostgreSQL | Double-entry ledger, immutable trade log |
| Venues | Pluggable adapters | Paper, Binance built; Alpaca, Luno, IBKR next |

### The three execution modes

The central abstraction. One codebase, three levels of risk:

- **SIMULATED** — synthetic prices, synthetic fills. No network. For backtests.
- **SHADOW** — real live market data, synthetic fills. **The default.** Real
  slippage conditions, zero money at risk.
- **LIVE** — real orders on the user's own venue account.

Every new strategy runs in SHADOW before it is trusted with money. This is a
product feature, a risk control, and the core of our commercial positioning
simultaneously.

---

## 4. Feature inventory

### Execution
- Multi-venue broker adapters behind a single contract
- Idempotent order submission (deterministic client order IDs — a retry after a
  network timeout cannot double-fill)
- Pessimistic paper fill model: crosses the spread, square-root market impact,
  real taker fees
- Venue trading-rule enforcement (min quantity, step size, min notional)

### Strategy
- Pluggable strategies as pure functions over candles — identical behaviour
  live and in backtest
- Built in: SMA crossover, RSI mean reversion
- Self-describing parameter schemas that generate the configuration UI
- Every fill records the signal that caused it

### Risk
- Position caps as a percentage of allocation
- Stop-loss and take-profit that **override the strategy**
- Drawdown limits that block new entries
- Risk control sits between strategy and venue — a strategy never polices itself

### Capital
- Double-entry ledger; no balance columns, balances always derived
- Allocation from wallet to bot as a reversible bookkeeping entry
- No platform custody

### Security
- Email + JWT with rotating refresh tokens
- TOTP two-factor authentication
- Fernet-encrypted venue API keys; key held outside the database
- Read-only keys rejected for live trading with an explicit error
- Live mode double-gated: client acknowledgement **and** independent server check

### Client
- Portfolio dashboard with live status rails
- Bot detail: equity curve, live indicator values, trade log, risk-veto banner
- Four-step creation wizard (strategy → market → risk → mode)
- SMART-Wallet with allocation breakdown
- Colourblind-safe P&L (teal/coral, not red/green)
- Reduced-motion support

---

## 5. Subscription model

### 5.1 Why subscription, and specifically why not performance fees

This is the most important commercial decision in the document.

**Subscription** makes TRADΞOS a software vendor. Revenue is predictable,
uncorrelated with markets, and does not depend on any user making money.

**Performance fees** would make TRADΞOS something else entirely. Charging a
share of profits on positions you manage moves you toward discretionary
financial services — in South Africa, a Category II FSP licence, with capital
adequacy requirements, key-individual qualifications, compliance officers, and
audited reporting. It also creates a direct conflict: you earn more when users
take more risk.

Subscription revenue also removes the commercial pressure that creates
guarantee claims in the first place. If you get paid whether or not a bot wins,
you have no reason to overstate what it can do.

**Decision: subscription only. No performance fees, no spread markup, no
payment for order flow.**

### 5.2 Tiers

Pricing in ZAR, SA-first, with indicative USD for international.

| | **Shadow** | **Trader** | **Pro** | **Desk** |
|---|---|---|---|---|
| **Price** | Free | R299/mo | R899/mo | R3,500/mo |
| | | ~$16 | ~$48 | ~$185 |
| **Target** | Learners, evaluators | Active retail | Serious retail | Small funds, prop |

| Feature | Shadow | Trader | Pro | Desk |
|---|---|---|---|---|
| Shadow-mode bots | 2 | 10 | Unlimited | Unlimited |
| Live-mode bots | — | 3 | 15 | Unlimited |
| Built-in strategies | 1 | All | All | All |
| Custom strategy parameters | Limited | ✓ | ✓ | ✓ |
| Backtesting | 30 days history | 2 years | Full history | Full history |
| Venues | Paper only | 1 | All | All |
| Candle intervals | 1h, 1d | All | All | All |
| Live WebSocket feed | ✓ | ✓ | ✓ | ✓ |
| Trade export (CSV) | — | ✓ | ✓ | ✓ |
| Multi-venue portfolio view | — | — | ✓ | ✓ |
| API access | — | — | ✓ | ✓ |
| Multiple seats | — | — | — | 5 included |
| Audit-grade reporting | — | — | — | ✓ |
| Support | Community | Email, 48h | Email, 12h | Named contact |

**Annual billing at 2 months free** (16.7% discount) — standard, improves cash
flow and reduces churn.

### 5.3 Why the free tier is shadow mode, not a trial

A 14-day trial pressures people to rush into live trading before they
understand the product. A permanently free shadow tier does the opposite: it
lets someone run a strategy for three months, watch it lose money on paper,
and *not* fund it. That is a better outcome for them and better for us — the
users who eventually upgrade have a validated strategy and churn far less.

It also makes the free tier genuinely useful rather than crippled, which is
what drives word of mouth in trading communities.

### 5.4 Indicative unit economics

Estimates for planning, not commitments.

**Cost per active user per month**

| Item | Shadow | Trader | Pro |
|---|---|---|---|
| Compute (Celery workers) | R4 | R14 | R45 |
| Database + Redis | R2 | R6 | R18 |
| Market data | R0 | R8 | R30 |
| Payments (~3%) | R0 | R9 | R27 |
| Support (allocated) | R1 | R12 | R55 |
| **Total** | **R7** | **R49** | **R175** |
| **Gross margin** | — | **84%** | **81%** |

Healthy SaaS margins. The dominant scaling cost is Celery compute, and it is
driven by bot count and candle interval, which is exactly what the tiers meter.
The pricing model and the cost model are aligned — that is not an accident and
it should stay true as you add features.

**Break-even sketch** (assuming R180k/month fixed cost: two engineers, infra
baseline, compliance):

- ~900 Trader subscribers, or
- ~250 Pro subscribers, or
- realistic mix: 500 Trader + 120 Pro + 15 Desk ≈ R310k MRR

### 5.5 Metrics that matter

- **Shadow → paid conversion** (target 4–8%)
- **Time-in-shadow before first live bot** — if this drops below ~3 weeks, the
  onboarding is pushing people too fast
- **Monthly churn** (target under 6% for Trader, under 3% for Pro)
- **Bots per active user** — the leading indicator of upgrade intent

Deliberately *not* tracked as a success metric: user P&L. If team incentives
are tied to whether users make money, guarantee claims re-enter through the
back door.

---

## 6. Regulatory posture (South Africa)

**Not legal advice.** This section frames questions for a financial services
lawyer, not answers.

### Current position: software vendor

Three design choices keep TRADΞOS on the software side of the line:

1. **No custody.** Funds remain in venue accounts the user controls. We never
   receive, hold, or transmit client money.
2. **No discretion.** The user configures every parameter. The platform
   executes their rules; it does not select strategies for them.
3. **No performance-linked revenue.** Subscription only.

### Open questions for counsel

- Does providing configurable strategies constitute **advice** under FAIS, even
  where the user chooses parameters? Where exactly is the line between a tool
  and a recommendation?
- Does automated execution on a user's behalf constitute an **intermediary
  service** requiring FSP registration?
- What disclosure is required at the point a user enables live trading?
- POPIA obligations around trading history and financial data
- Which of the above changes if we ever add custody, copy-trading, or a
  strategy marketplace?

### Hard lines

Regardless of how the above resolve:

- No guaranteed, projected, or implied return figures — anywhere, ever
- No testimonials featuring profit amounts
- No leaderboards ranking users by returns
- No referral scheme paying on deposits or trading volume
- Risk disclosure at live-mode activation, not buried in terms
- All performance figures labelled with their mode (simulated / shadow / live)

**Action: book a financial services lawyer before the first paying user.** An
hour of advice now costs less than a restructure later, and enormously less
than an enforcement action.

---

## 7. Roadmap

### Phase 1 — Validate (now → 8 weeks)
- Backtest runner with Sharpe, max drawdown, win rate
- Test suite covering the risk engine first
- Migrations, CI, staging environment
- **Ship shadow mode only.** No live trading, no custody, no payments.
- 30–50 design partners from SA trading communities

*Exit criterion: 20+ users have run a bot in shadow for 30+ days and can
articulate what they learned.*

### Phase 2 — Monetise (8 → 20 weeks)
- Subscription billing (Paystack for ZAR, Stripe for international)
- Tier enforcement and metering
- Live trading with user-supplied venue keys, behind the double gate
- Alpaca and Luno adapters
- Legal review complete before a single rand is charged

### Phase 3 — Deepen (20 → 40 weeks)
- Multi-venue portfolio view
- Public API
- IBKR adapter
- Desk tier: seats, audit reporting
- Strategy import (user-supplied logic in a sandbox)

### Explicitly deferred
- **MPC / custodial wallet** — months of work gated behind licensing we do not
  have and a business need that does not yet exist. The ledger schema already
  supports custody if that ever changes.
- **Copy-trading and strategy marketplace** — both almost certainly convert us
  into a regulated financial services provider. Revisit only with counsel.
- **Proprietary "AI" strategies** — we have no edge and claiming one would
  contradict Section 2.

---

## 8. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Regulatory action over positioning | **Critical** | Section 2 hard lines; counsel before launch |
| A bug causes real financial loss | **Critical** | Risk engine tests first; shadow-first launch; per-bot locks |
| Venue API key compromise | High | Fernet at rest, key outside DB, read-only default, IP allowlist guidance |
| Users blame us for losses | High | Mode labelling everywhere; no performance claims; risk disclosure at live activation |
| Strategies have no edge | Medium | Already true and already stated — we sell tooling, not alpha |
| Venue API changes break adapters | Medium | Adapter contract isolates blast radius; health checks |
| Celery cost scales badly | Medium | Tier metering aligned to bot count and interval |

### The risk worth naming plainly

The greatest danger to this project is not technical. It is the commercial
temptation to imply returns in order to convert subscribers faster. That
temptation will be strongest when growth is slow.

The architecture is honest. The prototype shows a bot losing money. The
subscription model means we get paid regardless. Everything is already in place
to build this without a single false claim — the only thing required is the
discipline not to make one.

---

*TRADΞOS™ — trading software. Not financial advice. Automated strategies can
and do lose money.*
