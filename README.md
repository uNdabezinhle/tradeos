# TRADΞOS™

**One wallet. Many bots. Many venues.**

Subscription software for configuring, validating, and executing automated trading strategies across the user's own broker venues.

> **TRADΞOS does not and cannot guarantee returns.** We sell execution discipline and honest shadow validation — not alpha. Automated strategies can and do lose money.

Phase 1 is **shadow-only**: real market structure via paper fills, zero money at risk. No custody, no performance fees, no live orders until legal review (see `docs/`).

## Docs

Start at [`docs/00-INDEX.md`](docs/00-INDEX.md).

| Audience | Path |
|---|---|
| Engineer | README → Architecture → Data Model → Ways of Working |
| Product | DOCUMENT.md → SRS → Backlog |
| Compliance | DOCUMENT.md §2/§6 → Compliance → Security |

## Stack

| Layer | Tech |
|---|---|
| Client | Flutter (iOS / Android / Web) — scaffold in later sprint |
| API | Django REST Framework + SimpleJWT |
| Engine | Celery + Redis (per-bot locks) |
| Realtime | Django Channels (thin change notifications) |
| Data | PostgreSQL double-entry ledger |

## Also in this repo

| Path | What |
|---|---|
| [`deploy/ec2/`](deploy/ec2/README.md) | One-command staging deploy of the full stack on a small EC2 instance (live trading off) |
| [`examples/simple-bot/`](examples/simple-bot/README.md) | Standalone, educational Python bot (backtester + Alpaca paper trading). Not part of the platform |

## Design partners

See [`docs/13-DESIGN-PARTNER-GUIDE.md`](docs/13-DESIGN-PARTNER-GUIDE.md) for the 15-minute shadow-only path.

```powershell
# Partner demo (API + Celery worker + beat)
.\scripts\dev_demo.ps1
# or: .\scripts\dev_demo.ps1 -Docker

# other terminal
python scripts\smoke_api.py
python scripts\staging_smoke.py
cd app
flutter run -d chrome --dart-define=TRADEOS_API=http://127.0.0.1:8000
```

See [`docs/15-PARTNER-DEMO-AND-STAGING.md`](docs/15-PARTNER-DEMO-AND-STAGING.md).

Ops kill switch (stops running bots):

```bash
cd backend
python manage.py kill_switch --dry-run
python manage.py kill_switch              # all running
python manage.py kill_switch --live-only  # live mode only
```

## Quick start (backend)

```bash
# Python 3.12+ recommended
python -m venv .venv
# Windows:
.\.venv\Scripts\Activate.ps1
# Unix:
# source .venv/bin/activate

cd backend
pip install -r requirements.txt
cp .env.example .env
# Optional: set CREDENTIAL_KEY
# python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

python manage.py migrate
python manage.py runserver
```

API base: `http://127.0.0.1:8000/api/v1/`

### Docker

```bash
# Generate a Fernet key and export CREDENTIAL_KEY, then:
docker compose up --build
```

### Tests

```bash
cd backend
pytest -q
```

### API smoke (server must be running)

```bash
# terminal 1
cd backend && python manage.py runserver
# terminal 2
python scripts/smoke_api.py
```

Coverage priority (doc 07): **RiskManager → ledger → idempotency → paper fills**.

### Example: register and create a shadow bot

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/register/ \
  -H "Content-Type: application/json" \
  -d '{"email":"trader@example.co.za","password":"SecurePass1234!","country":"ZA"}'

curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"email":"trader@example.co.za","password":"SecurePass1234!"}'
# → use access token as Bearer
```

## Repository layout

```
backend/
  accounts/   # User, TOTP, Fernet venue credentials, control audit log
  wallet/     # Double-entry ledger (no balance columns)
  bots/       # Bot lifecycle, strategies, RiskManager, tick engine
  brokers/    # BrokerAdapter contract + paper engine
  realtime/   # WebSocket feed
  config/     # Django settings, Celery, ASGI
docs/         # Full SDLC documentation set
```

## Hard product lines

- No custody of client funds
- No performance fees or share of trading profit
- No guaranteed / projected / implied returns — anywhere
- Every performance figure labelled SIMULATED / SHADOW / LIVE
- New bots default to SHADOW; LIVE requires server-side acknowledgement

## Flutter client

```bash
cd app
flutter pub get
# Desktop / web against local API:
flutter run -d chrome --dart-define=TRADEOS_API=http://127.0.0.1:8000
# Android emulator (default host 10.0.2.2:8000):
flutter run
```

Screens: login/register (+ TOTP field), portfolio, bot detail, four-step create wizard,
wallet (demo seed), backtest (SIMULATED label + disclaimer).

## Status

Phase 1 foundation:

- [x] Repo scaffold, migrations, CI
- [x] Auth (register, JWT, TOTP endpoints)
- [x] Double-entry wallet + allocation API + seed cash (DEBUG / management command)
- [x] Bot CRUD + controls + strategy schemas
- [x] RiskManager + paper broker + tick engine
- [x] Backtest API (SIMULATED + disclaimer)
- [x] Binance public data + shadow paper fills
- [x] Flutter client (portfolio, wizard, wallet, backtest, WebSocket feed)
- [x] Core test suite
- [x] Phase 2 scaffold + outstanding hardening (interval beat, recovery codes, POPIA APIs, Paystack/Stripe clients, Luno/Alpaca, CSV export, alerts/Sentry hooks, legal drafts) — **production live/billing still flag-gated**

---

*TRADΞOS™ — trading software. Not financial advice.*
