# 09 — Risk Register

**Owner:** Eng lead · **Review:** monthly
Score = Likelihood (1–5) × Impact (1–5).

## Critical (score ≥ 15)

| ID | Risk | L | I | Score | Mitigation | Owner | Status |
|---|---|---|---|---|---|---|---|
| R-01 | Return guarantees or implied performance claims appear in marketing, triggering regulatory action | 3 | 5 | **15** | DOCUMENT.md §2 hard lines; every asset reviewed against them; no team metric tied to user P&L | Product | Open |
| R-02 | Engine bug causes real financial loss for a user | 3 | 5 | **15** | Risk engine coverage 95%; shadow-first launch; idempotency; per-bot locks | Eng lead | **Mitigating — no tests exist yet** |
| R-03 | `CREDENTIAL_KEY` lost or leaked | 2 | 5 | **10→** | Secrets manager; offline backup; rotation runbook **pending** | Security | Open |

## High (8–14)

| ID | Risk | L | I | Score | Mitigation | Status |
|---|---|---|---|---|---|---|
| R-04 | Launching live trading before legal review | 3 | 5 | 15 | **Hard gate: E8 cannot start until doc 10 review completes** | Controlled |
| R-05 | Venue API key compromise via our systems | 2 | 5 | 10 | Fernet at rest, key outside DB, read-only default, no logging | Mitigated |
| R-06 | Users blame the platform for trading losses | 4 | 3 | 12 | Mode labelling everywhere; no performance claims; immutable audit trail reconstructs every decision | Mitigated |
| R-07 | Zero test coverage on financial code | 4 | 4 | 16 | Doc 07 first-sprint backlog | **Open — highest actionable risk** |
| R-08 | Venue API breaking change halts trading | 3 | 3 | 9 | Adapter contract isolates blast radius; nightly contract tests; health checks | Partial |
| R-09 | Key-person dependency on a two-person team | 4 | 3 | 12 | This documentation set; ADRs capture reasoning, not just decisions | Mitigating |

## Medium (4–7)

| ID | Risk | Score | Mitigation |
|---|---|---|---|
| R-10 | Celery compute cost scales badly | 6 | Tier metering aligned to bot count and interval; ADR-010 revisit at 500 bots |
| R-11 | Shadow → paid conversion below 4% | 6 | Backtesting as the upgrade hook; measure time-in-shadow |
| R-12 | Strategies have no edge and users notice | 6 | **Already stated openly.** We sell tooling, not alpha — this is positioning, not a defect |
| R-13 | Flutter web bundle too heavy | 4 | Deferred loading; measure before optimising |
| R-14 | POPIA breach notification obligation | 6 | Data minimisation; encryption; doc 12 incident procedure |

## Retired

| ID | Risk | Why retired |
|---|---|---|
| R-00 | Custody of client funds | ADR-006 — we do not hold funds. Removes the highest-value attack target and the heaviest licensing burden simultaneously. |

## The risk worth naming plainly

The greatest danger to this project is not technical. It is the commercial
temptation to imply returns in order to convert subscribers faster, and it will
be strongest when growth is slow.

Everything needed to build this honestly is already in place: the architecture
is sound, the prototype openly shows a bot losing money, and subscription
revenue means the company is paid regardless of user outcomes. The only
remaining requirement is the discipline not to make a claim we cannot defend.
