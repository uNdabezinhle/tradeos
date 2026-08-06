# Phase 2 — Live trading, billing, observability

**Status:** Scaffolded behind feature flags.  
**Hard gate:** Do not set `LEGAL_LIVE_APPROVED=True` or `BILLING_ENABLED=True` until legal review (doc 10) is complete.

## Feature flags

| Env var | Default | Meaning |
|---|---|---|
| `LIVE_TRADING_ENABLED` | `False` | Ops/engineering ready for live adapters |
| `LEGAL_LIVE_APPROVED` | `False` | Counsel has signed off FAIS/live positioning |
| `BILLING_ENABLED` | `False` | Real Paystack/Stripe charges allowed |
| `BINANCE_TESTNET` | `True` | Use Binance testnet for live keys |

Both live flags must be true for live order placement. Billing is independent but also gated.

## Live trading gates (E8)

1. Platform: `LIVE_TRADING_ENABLED` ∧ `LEGAL_LIVE_APPROVED`
2. User: TOTP enabled + `POST /auth/live/enable/` with `acknowledge_live_risk`
3. Bot create: `execution_mode=live` requires acknowledgement
4. Bot start: credential exists, **not** read-only, tier allows live bots
5. Engine: decrypts keys only inside tick; never returns plaintext

### API

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/auth/live/enable/` | User opt-in after TOTP |
| `POST /api/v1/auth/credentials/health/` | Pre-flight key check |
| `POST /api/v1/bots/{id}/reconcile/` | Local vs venue position |
| `POST /api/v1/ops/kill-switch/` | Stop running bots |

## Billing (E10)

Tiers: Shadow (free) → Trader → Pro → Desk (ZAR-first). **No performance fees.**

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/billing/tiers/` | Public tier catalogue |
| `GET /api/v1/billing/subscription/` | Current plan + limits |
| `POST /api/v1/billing/subscription/checkout/` | Paystack/Stripe session or dry-run |
| `POST /api/v1/billing/subscription/cancel/` | Cancel; pause excess bots (FR-083) |
| `POST /api/v1/billing/webhooks/paystack/` | Signed webhook |
| `POST /api/v1/billing/webhooks/stripe/` | Webhook stub |

**DEBUG dry-run:** `{"tier":"trader","dry_run_activate":true}` upgrades without payment when `BILLING_ENABLED=False`.

## Venues (E9)

| Venue | Shadow | Live |
|---|---|---|
| Paper | ✓ | n/a |
| Binance | Public data + paper fills | HMAC adapter (testnet default) |
| Alpaca | Scaffold | Scaffold (legal gate) |
| Luno / IBKR | — | Planned |

## Observability (E11)

- `GET /api/v1/ops/health/` — liveness + flag surface
- `GET /api/v1/ops/metrics/` — staff counts
- Structured loggers for `billing`, `bots`
- Kill switch management command + API

## Implemented engineering (flags still off by default)

- Interval-aware beat dispatch; `pause_beat` / kill switch pauses fan-out
- TOTP recovery codes; POPIA export + delete APIs
- CSV trade export (paid tiers; DEBUG allows)
- Paystack initialize + Stripe Checkout session clients; invoices; annual interval
- Luno public adapter; Alpaca market order path
- Adapter contract tests; load_test_ticks script
- JSON logs (optional), Sentry DSN hook, alert webhook
- Draft legal templates under `legal/`
- Desk multi-seat invites (5 seats) + Pro/Desk API keys + `/api/v1/public/`
- Luno signed balance/order paths; IBKR TWS scaffold
- Mocked live tick E2E; `manage.py check_prod_ready`

## Go-live checklist

- [ ] Legal memo on FAIS / intermediary status (counsel — not software)
- [ ] Finalise `legal/PRIVACY_POLICY.md` + appoint Information Officer
- [ ] Finalise `legal/TERMS_OF_SERVICE.md`
- [ ] Counsel-approved live disclosure (see `legal/LIVE_RISK_DISCLOSURE.md`)
- [ ] `LEGAL_LIVE_APPROVED=True` in secrets manager only
- [ ] Paystack + Stripe keys in production secrets
- [ ] Staging kill-switch + pause_beat drill
- [ ] Reconciliation alerts webhook configured (`ALERT_WEBHOOK_URL`)
