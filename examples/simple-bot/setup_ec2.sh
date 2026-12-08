#!/usr/bin/env bash
# =============================================================================
# simplebot: paper-trading bot on a fresh Ubuntu 24.04 EC2 instance
#
# Clones the tradeos repo, builds examples/simple-bot in Docker and runs it
# under systemd (starts on boot, restarts on crash).
#
#   chmod +x setup_ec2.sh && ./setup_ec2.sh
#   BRANCH=my-branch ./setup_ec2.sh
#
# For the full TRADΞOS platform instead, use deploy/ec2/setup_ec2.sh.
# =============================================================================
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/uNdabezinhle/tradeos.git}"
BRANCH="${BRANCH:-main}"
SWAP_SIZE="${SWAP_SIZE:-2G}"
REPO_DIR="${REPO_DIR:-/opt/tradeos}"
APP_DIR="$REPO_DIR/examples/simple-bot"
SERVICE_NAME="simplebot"
RUN_USER="${SUDO_USER:-$(whoami)}"

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }

log "Updating system packages"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl git gnupg unattended-upgrades
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

if ! swapon --show | grep -q '/swapfile'; then
    log "Creating ${SWAP_SIZE} swap file"
    sudo fallocate -l "$SWAP_SIZE" /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

if ! command -v docker >/dev/null; then
    log "Installing Docker"
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    sudo chmod a+r /etc/apt/keyrings/docker.gpg
    # shellcheck disable=SC1091
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -y
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
    sudo usermod -aG docker "$RUN_USER"
fi
sudo mkdir -p /etc/docker
echo '{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "5" } }' \
    | sudo tee /etc/docker/daemon.json >/dev/null
sudo systemctl enable docker
sudo systemctl restart docker

if [[ -d "$REPO_DIR/.git" ]]; then
    log "Updating ${REPO_DIR} to origin/${BRANCH}"
    sudo git -C "$REPO_DIR" fetch origin "$BRANCH"
    sudo git -C "$REPO_DIR" checkout "$BRANCH"
    sudo git -C "$REPO_DIR" pull --ff-only origin "$BRANCH"
else
    log "Cloning ${REPO_URL} (${BRANCH})"
    sudo git clone --branch "$BRANCH" "$REPO_URL" "$REPO_DIR"
fi
sudo chown -R "$RUN_USER":"$RUN_USER" "$REPO_DIR"
mkdir -p "$APP_DIR"/{logs,models}

if [[ ! -f "$APP_DIR/.env" ]]; then
    (umask 077 && cp "$APP_DIR/.env.example" "$APP_DIR/.env")
fi

log "Installing systemd service '${SERVICE_NAME}'"
sudo tee "/etc/systemd/system/${SERVICE_NAME}.service" >/dev/null <<EOF
[Unit]
Description=simplebot paper-trading bot (Docker Compose)
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/docker compose up -d --build
ExecStop=/usr/bin/docker compose down
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAME}.service"

if grep -qE '^ALPACA_API_KEY=$' "$APP_DIR/.env"; then
    warn "Alpaca keys not set. Service enabled but NOT started."
    cat <<EOF

  1. nano ${APP_DIR}/.env          # paste Alpaca PAPER keys
  2. sudo systemctl start ${SERVICE_NAME}
  3. docker logs -f simplebot
EOF
else
    sudo systemctl restart "${SERVICE_NAME}.service"
    log "Started. Logs: docker logs -f simplebot"
fi
