# 08 — Deployment Runbook

**Owner:** DevOps · **Review:** per release

## Environments

| | Local | Staging | Production |
|---|---|---|---|
| Venue endpoints | Paper only | **Sandbox only** | Production |
| Live trading | Disabled | Disabled | Gated |
| Data | Synthetic | Synthetic | Real |
| `DEBUG` | True | False | False (boot check enforces) |
| Secrets | `.env` | Secrets manager | Secrets manager |

**Staging MUST NOT be able to reach a production venue endpoint.** Enforce at
the network layer, not by configuration — a config mistake in staging that
places a real order is a foreseeable and preventable disaster.

## First-time setup

```bash
cd backend
cp .env.example .env
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# paste as CREDENTIAL_KEY; set SECRET_KEY separately

docker compose up -d
docker compose exec api python manage.py makemigrations accounts wallet bots
docker compose exec api python manage.py migrate
docker compose exec api python manage.py createsuperuser

cd ../app
flutter pub get
flutter run --dart-define=TRADEOS_API=http://10.0.2.2:8000
```

`10.0.2.2` is how the Android emulator reaches the host. Use your LAN IP for a
physical device.

### Single-host staging on EC2

For design-partner demos on one small instance, see
[`deploy/ec2/README.md`](../deploy/ec2/README.md). It runs the staging
profile with live trading off and the API bound to localhost.

## Release procedure

**Pre-flight**
1. All CI gates green on the release commit
2. Migrations applied and verified on staging
3. Load test passed if the engine changed
4. Changelog written
5. Rollback plan confirmed (below)

**Deploy**
1. Announce a maintenance window if migrations are not backward compatible
2. **Pause the beat scheduler** — stops new ticks cleanly
3. Wait for in-flight tasks to drain (≤ 5 min; lock TTL is 300s)
4. Apply migrations
5. Deploy API, then workers
6. Smoke test: login, list bots, single manual tick on a staging bot
7. Resume beat
8. Watch error rate and tick latency for 30 minutes

**Order matters.** Workers deploy after the API so a worker never runs against
a schema the API has not yet seen.

## Rollback

| Situation | Action |
|---|---|
| Code fault, schema unchanged | Redeploy previous image; ~2 min |
| Code fault, schema changed backward-compatibly | Redeploy previous image; leave schema |
| Schema fault | Restore from PITR snapshot; **pause all bots first** |
| Engine placing wrong orders | **Kill switch: pause beat, pause all live bots**, then diagnose |

The kill switch is the first move in any incident involving live orders. Stop
the bleeding, then investigate.

## Backups

| Asset | Frequency | Retention | Restore tested |
|---|---|---|---|
| PostgreSQL | Continuous PITR | 30 days | **Quarterly — mandatory** |
| `CREDENTIAL_KEY` | On rotation | Indefinite, offline | On rotation |
| Secrets | Versioned in manager | 90 days | Quarterly |

**An untested backup is not a backup.** Quarterly restore drills are not
optional; RPO is 15 min and RTO is 4 h (NFR-014/015) and neither is credible
until a restore has actually been rehearsed.

**Losing `CREDENTIAL_KEY` is unrecoverable** — every user must re-enter their
venue keys. Store it separately from the database backup, offline.

## Monitoring

| Signal | Threshold | Severity |
|---|---|---|
| Ledger imbalance detected | Any | **Sev-1** |
| Duplicate `client_order_id` fill | Any | **Sev-1** |
| Live order placed by a bot in shadow mode | Any | **Sev-1** |
| Bot error rate | > 5% over 10 min | Sev-2 |
| Missed ticks | > 0.1% | Sev-2 |
| API 5xx | > 1% over 5 min | Sev-2 |
| Tick latency p95 | > 3 s | Sev-3 |
| Venue rate-limit hits | > 10/min | Sev-3 |

## Scaling

Workers scale horizontally, sharded by bot ID. Current bottleneck is a fresh
event loop and HTTP client per tick (ADR-010) — revisit at ~500 concurrent bots.
Beat is a singleton and must not be replicated.
