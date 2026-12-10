#!/usr/bin/env bash
# Runs ON the EC2 server, invoked by .github/workflows/deploy-ec2.yml.
#
#   deploy_release.sh <git-sha> <branch> <web-tarball>
#
# 1. Checks out exactly <git-sha> in /opt/tradeos (fetched from <branch>)
# 2. Rebuilds and restarts the stack (the api container runs migrations on start)
# 3. Waits for /api/v1/ops/health/; on failure rolls back to the previous commit
# 4. Swaps in the new Flutter web build atomically, refreshes admin static files
# 5. Makes sure Caddy serves /static/* and reloads it
set -euo pipefail

SHA="${1:?git sha required}"
BRANCH="${2:?branch required}"
WEB_TAR="${3:?web tarball required}"
APP_DIR="${APP_DIR:-/opt/tradeos}"
WEB_DIR=/var/www/tradeos
STATIC_DIR=/var/www/tradeos-static
C="-f docker-compose.yml -f docker-compose.staging.yml -f deploy/ec2/docker-compose.ec2.yml"

log() { printf '\n==> %s\n' "$*"; }
healthy() {
    for _ in $(seq 1 60); do
        curl -fsS http://127.0.0.1:8000/api/v1/ops/health/ >/dev/null 2>&1 && return 0
        sleep 5
    done
    return 1
}

cd "$APP_DIR"
PREV="$(sudo git rev-parse HEAD)"
log "Deploying ${SHA:0:7} from ${BRANCH} (was ${PREV:0:7})"
sudo git fetch --quiet origin "$BRANCH"
sudo git cat-file -e "${SHA}^{commit}" || { echo "Commit $SHA not found on $BRANCH"; exit 1; }
sudo git checkout --quiet --force "$SHA"

log "Building and restarting containers"
sudo docker compose $C up -d --build --remove-orphans

log "Waiting for the API"
if ! healthy; then
    echo "API unhealthy after deploy — recent api logs:"
    sudo docker compose $C logs --tail 60 api || true
    log "Rolling back to ${PREV:0:7}"
    sudo git checkout --quiet --force "$PREV"
    sudo docker compose $C up -d --build --remove-orphans
    healthy && echo "Rollback healthy." || echo "Rollback ALSO unhealthy — investigate now."
    exit 1
fi
sudo docker compose $C ps --format '{{.Service}}: {{.Status}}'

log "Publishing web app"
NEW="${WEB_DIR}.new"
sudo rm -rf "$NEW" && sudo mkdir -p "$NEW"
sudo tar -xzf "$WEB_TAR" -C "$NEW"
[[ -f "$NEW/index.html" ]] || { echo "web tarball has no index.html"; exit 1; }
sudo rm -rf "${WEB_DIR}.prev"
[[ -d "$WEB_DIR" ]] && sudo mv "$WEB_DIR" "${WEB_DIR}.prev"
sudo mv "$NEW" "$WEB_DIR"

log "Admin static files"
sudo docker compose $C exec -T api python manage.py collectstatic --noinput | tail -1
sudo mkdir -p "$STATIC_DIR"
sudo docker cp "$(sudo docker compose $C ps -q api)":/app/staticfiles/. "$STATIC_DIR"/

if [[ -f /etc/caddy/Caddyfile ]]; then
    if ! grep -q "$STATIC_DIR" /etc/caddy/Caddyfile; then
        log "Adding /static route to Caddy"
        sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak
        sudo python3 - "$STATIC_DIR" <<'PY'
import sys
p = "/etc/caddy/Caddyfile"
s = open(p).read()
block = f"\thandle_path /static/* {{\n\t\troot * {sys.argv[1]}\n\t\tfile_server\n\t}}\n\t@backend"
open(p, "w").write(s.replace("\t@backend", block, 1))
PY
    fi
    sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
    sudo systemctl reload caddy
fi

rm -f "$WEB_TAR"
free -m | sed -n 2,3p
log "DEPLOY_OK ${SHA:0:7}"
