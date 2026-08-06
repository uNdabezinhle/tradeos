# Partner demo, staging smoke, Paystack sandbox

## 1. Partner demo stack

**Always run API + Celery worker + Beat** so scheduled ticks work.

```powershell
# Windows — API foreground, worker+beat in new windows
.\scripts\dev_demo.ps1

# Or Docker (recommended for partners)
.\scripts\dev_demo.ps1 -Docker
```

```bash
# Unix-ish
docker compose up --build
```

Then:

```bash
flutter run -d chrome --dart-define=TRADEOS_API=http://127.0.0.1:8000
python scripts/smoke_api.py
python scripts/staging_smoke.py
```

### In-app checklist

Portfolio shows **Partner checklist** driven by `GET /api/v1/ops/demo-status/`  
(with JWT: `checklist_progress` is filled).

Warnings include beat-paused and `CELERY_TASK_ALWAYS_EAGER`.

## 2. Staging smoke automation

```bash
python scripts/staging_smoke.py --base http://127.0.0.1:8000
python scripts/staging_smoke.py --prod-check
# Exit non-zero on any failure:
python scripts/staging_smoke.py --prod-check --strict
```

Covers health, demo-status, optional `check_prod_ready`, and full partner API path  
including billing dry-run/sandbox probe.

```bash
cd backend
python manage.py check_prod_ready
python manage.py check_prod_ready --strict
```

Staging compose:

```bash
docker compose -f docker-compose.yml -f docker-compose.staging.yml up --build
```

## 3. Paystack sandbox E2E (no live legal go-live)

| Mode | How |
|---|---|
| **Mock (DEBUG, no keys)** | `POST checkout` with `"mock": true` → fake `authorization_url` → `POST verify` with `"mock": true` |
| **Paystack test keys** | Set `PAYSTACK_SECRET_KEY=sk_test_...`, `PAYSTACK_PUBLIC_KEY=pk_test_...`, optional `PAYSTACK_SANDBOX=True` |
| **Production charges** | Requires counsel + `BILLING_ENABLED=True` + **live** keys — not for design partners |

### API

```http
POST /api/v1/billing/subscription/checkout/
{"tier":"trader","provider":"paystack","mock":true}

POST /api/v1/billing/subscription/paystack/verify/
{"reference":"<from checkout>","mock":true}
```

Flutter Subscription screen: **Sandbox checkout** → opens URL (or copies it) → **Verify payment**.

### Hard lines

- No performance fees  
- No return guarantees  
- Do not enable `BILLING_ENABLED` with `sk_test_` in real production  
- `check_prod_ready` fails if `BILLING_ENABLED` + test key  

---

*TRADΞOS — tooling, not alpha.*
