#!/usr/bin/env bash
# =============================================================================
# TRADΞOS — single-host staging deploy on a fresh Ubuntu 24.04 EC2 instance
#
# Runs the full stack (Postgres, Redis, API, Celery worker, Celery beat) with
# the staging overlay: DEBUG=False, sandbox venues only, live trading OFF.
#
# Recommended instance: t4g.small (2 GB, arm64). t3.micro works with swap.
# Security group: inbound SSH (22) from your IP only. Nothing else.
#
# Usage, on the instance:
#   chmod +x setup_ec2.sh
#   ./setup_ec2.sh                       # public repo, main branch
#   BRANCH=my-branch ./setup_ec2.sh      # deploy another branch
#
# Private repo: add a read-only deploy key to the instance first and use
#   REPO_URL=git@github.com:uNdabezinhle/tradeos.git ./setup_ec2.sh
#
# Re-running is safe: it pulls the latest code and keeps the existing .env.
# =============================================================================
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/uNdabezinhle/tradeos.git}"
BRANCH="${BRANCH:-main}"
SWAP_SIZE="${SWAP_SIZE:-2G}"
APP_DIR="${APP_DIR:-/opt/tradeos}"
SERVICE_NAME="tradeos"
RUN_USER="${SUDO_USER:-$(whoami)}"

COMPOSE_FILES="-f docker-compose.yml -f docker-compose.staging.yml -f deploy/ec2/docker-compose.ec2.yml"

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[x] %s\033[0m\n' "$*" >&2; exit 1; }

command -v sudo >/dev/null || die "sudo is required"

# -----------------------------------------------------------------------------
# 1. OS updates + automatic security patches
# -----------------------------------------------------------------------------
log "Updating system packages"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    ca-certificates curl git gnupg openssl unattended-upgrades
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

# -----------------------------------------------------------------------------
# 2. Swap (five Python/DB containers on 1-2 GB of RAM need headroom)
# -----------------------------------------------------------------------------
if ! swapon --show | grep -q '/swapfile'; then
    log "Creating ${SWAP_SIZE} swap file"
    sudo fallocate -l "$SWAP_SIZE" /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
    echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf >/dev/null
    sudo sysctl -p /etc/sysctl.d/99-swappiness.conf
fi

# -----------------------------------------------------------------------------
# 3. Docker Engine + Compose plugin (official repo; x86_64 and arm64)
# -----------------------------------------------------------------------------
if ! command -v docker >/dev/null; then
    log "Installing Docker"
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
        | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    sudo chmod a+r /etc/apt/keyrings/docker.gpg
    # shellcheck disable=SC1091
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -y
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
    sudo usermod -aG docker "$RUN_USER"
fi

# Cap container logs so they can't fill the EBS volume
sudo mkdir -p /etc/docker
echo '{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "5" } }' \
    | sudo tee /etc/docker/daemon.json >/dev/null
sudo systemctl enable docker
sudo systemctl restart docker

# -----------------------------------------------------------------------------
# 4. Clone or update the repo
# -----------------------------------------------------------------------------
if [[ -d "$APP_DIR/.git" ]]; then
    log "Updating ${APP_DIR} to origin/${BRANCH}"
    sudo git -C "$APP_DIR" fetch origin "$BRANCH"
    sudo git -C "$APP_DIR" checkout "$BRANCH"
    sudo git -C "$APP_DIR" pull --ff-only origin "$BRANCH"
else
    log "Cloning ${REPO_URL} (${BRANCH}) into ${APP_DIR}"
    sudo git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi
sudo chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR"

# -----------------------------------------------------------------------------
# 5. Secrets: repo-root .env, read by Docker Compose for ${VAR} substitution.
#    Generated once; never overwritten; gitignored.
# -----------------------------------------------------------------------------
ENV_FILE="$APP_DIR/.env"
if [[ ! -f "$ENV_FILE" ]]; then
    log "Generating secrets in ${ENV_FILE}"
    # Fernet key = url-safe base64 of 32 random bytes
    CREDENTIAL_KEY="$(openssl rand -base64 32 | tr '+/' '-_')"
    umask 077
    cat > "$ENV_FILE" <<EOF
# Generated by deploy/ec2/setup_ec2.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ)
# NEVER commit this file.

POSTGRES_PASSWORD=$(openssl rand -hex 24)
STAGING_SECRET_KEY=$(openssl rand -hex 32)

# Encrypts users' venue API keys. LOSING THIS IS UNRECOVERABLE —
# copy it somewhere offline now (password manager), separate from DB backups.
CREDENTIAL_KEY=${CREDENTIAL_KEY}

# Add your domain here if you put a reverse proxy in front of the API
ALLOWED_HOSTS=localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:3000,http://localhost:8080,http://127.0.0.1:8080

SENTRY_DSN=
EOF
    chmod 600 "$ENV_FILE"
    warn "Back up CREDENTIAL_KEY from ${ENV_FILE} to an offline location NOW."
else
    log "Keeping existing ${ENV_FILE}"
fi

for var in POSTGRES_PASSWORD STAGING_SECRET_KEY CREDENTIAL_KEY; do
    grep -qE "^${var}=.+" "$ENV_FILE" || die "${var} is empty in ${ENV_FILE}"
done

# -----------------------------------------------------------------------------
# 6. systemd unit: start on boot, rebuild on (re)start, stop cleanly
# -----------------------------------------------------------------------------
log "Installing systemd service '${SERVICE_NAME}'"
sudo tee "/etc/systemd/system/${SERVICE_NAME}.service" >/dev/null <<EOF
[Unit]
Description=TRADEOS staging stack (Docker Compose)
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/docker compose ${COMPOSE_FILES} up -d --build --remove-orphans
ExecStop=/usr/bin/docker compose ${COMPOSE_FILES} down
TimeoutStartSec=1200

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAME}.service"
log "Building and starting the stack (first build takes several minutes)"
sudo systemctl restart "${SERVICE_NAME}.service"

# -----------------------------------------------------------------------------
# 7. Health check
# -----------------------------------------------------------------------------
log "Waiting for the API health endpoint"
for _ in $(seq 1 40); do
    if curl -fsS http://127.0.0.1:8000/api/v1/ops/health/ >/dev/null 2>&1; then
        log "API is healthy"
        HEALTHY=1
        break
    fi
    sleep 5
done
[[ "${HEALTHY:-0}" == 1 ]] || warn "API not healthy yet — check: cd ${APP_DIR} && docker compose ${COMPOSE_FILES} logs api"

cat <<EOF

Next steps
  1. Create an admin user:
       cd ${APP_DIR} && sudo docker compose ${COMPOSE_FILES} exec api python manage.py createsuperuser
  2. From your laptop, open a tunnel and use the API at http://127.0.0.1:8000 :
       ssh -i key.pem -L 8000:127.0.0.1:8000 ubuntu@<instance-ip>
       flutter run -d chrome --dart-define=TRADEOS_API=http://127.0.0.1:8000
  3. Smoke test through the tunnel:
       python scripts/staging_smoke.py --base http://127.0.0.1:8000

Operations
  Logs:        cd ${APP_DIR} && docker compose ${COMPOSE_FILES} logs -f
  Deploy:      BRANCH=${BRANCH} ${APP_DIR}/deploy/ec2/setup_ec2.sh
  Stop:        sudo systemctl stop ${SERVICE_NAME}
  Kill switch: cd ${APP_DIR} && docker compose ${COMPOSE_FILES} exec api python manage.py kill_switch

(Log out and back in once so 'docker' works without sudo.)
EOF
