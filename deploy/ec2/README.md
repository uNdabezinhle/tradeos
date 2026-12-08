# EC2 single-host staging deploy

Runs the whole TRADΞOS stack (Postgres, Redis, API, Celery worker, Celery beat)
on one small EC2 instance, using the **staging** profile:

- `DEBUG=False`, enforced at boot
- `LIVE_TRADING_ENABLED=False`, `LEGAL_LIVE_APPROVED=False`, `BINANCE_TESTNET=True`
- Postgres and Redis are not published on the host
- The API listens on `127.0.0.1:8000` only. Reach it through an SSH tunnel.

This is for design-partner demos and staging. It is **not** production. There's
no PITR backups, no managed secrets and no network-level egress block (see
[08-DEPLOYMENT-RUNBOOK](../../docs/08-DEPLOYMENT-RUNBOOK.md)).

## 1. Launch the instance

| Setting | Value |
|---|---|
| AMI | Ubuntu Server 24.04 LTS (arm64 for t4g, x86_64 for t3) |
| Type | **t4g.small** (2 GB) recommended; t3.micro (1 GB) works with swap |
| Disk | 20 GB gp3 |
| Security group | Inbound **SSH 22 from your IP only** |

Free-tier note: accounts created on/after 15 Jul 2025 get t3/t4g micro and small
on the credit-based Free plan. Set an AWS Budgets alert either way.

## 2. Run the setup script

```bash
scp -i key.pem deploy/ec2/setup_ec2.sh ubuntu@<ip>:~
ssh -i key.pem ubuntu@<ip>
chmod +x setup_ec2.sh
./setup_ec2.sh                    # or: BRANCH=my-branch ./setup_ec2.sh
```

The script:

1. Updates Ubuntu and turns on unattended security upgrades
2. Adds a 2 GB swap file
3. Installs Docker and the Compose plugin, and caps container log size
4. Clones the repo to `/opt/tradeos`
5. Generates `/opt/tradeos/.env` (mode 600) with random `POSTGRES_PASSWORD`,
   `STAGING_SECRET_KEY` and a Fernet `CREDENTIAL_KEY`
6. Installs a `tradeos` systemd unit that starts the stack at boot
7. Waits for `GET /api/v1/ops/health/`

> **Back up `CREDENTIAL_KEY` offline right away.** If you lose it, every user
> has to re-enter their venue keys.

## 3. Use it

```bash
# Laptop: tunnel the API
ssh -i key.pem -L 8000:127.0.0.1:8000 ubuntu@<ip>

# Then, locally
flutter run -d chrome --dart-define=TRADEOS_API=http://127.0.0.1:8000
python scripts/staging_smoke.py --base http://127.0.0.1:8000
```

Create an admin user on the instance:

```bash
cd /opt/tradeos
C="-f docker-compose.yml -f docker-compose.staging.yml -f deploy/ec2/docker-compose.ec2.yml"
docker compose $C exec api python manage.py createsuperuser
```

## Operations

| Task | Command (in `/opt/tradeos`, with `$C` as above) |
|---|---|
| Logs | `docker compose $C logs -f api worker beat` |
| Deploy new code | `BRANCH=main ./deploy/ec2/setup_ec2.sh` |
| Restart | `sudo systemctl restart tradeos` |
| Stop | `sudo systemctl stop tradeos` |
| Kill switch | `docker compose $C exec api python manage.py kill_switch` |
| DB dump | `docker compose $C exec db pg_dump -U tradeos tradeos \| gzip > backup.sql.gz` |

For releases that change the schema, follow the runbook order: pause beat,
drain, migrate, then deploy API, then workers.

## Files

- `setup_ec2.sh`: idempotent bootstrap and deploy script
- `docker-compose.ec2.yml`: overlay on top of `docker-compose.yml` and
  `docker-compose.staging.yml`. Needs Docker Compose 2.24.4 or later for `!reset`/`!override`.
