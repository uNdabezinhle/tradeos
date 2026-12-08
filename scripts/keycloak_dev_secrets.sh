#!/usr/bin/env bash
# Add random Keycloak secrets to the repo-root .env (read by Docker Compose).
# Safe to re-run: existing values are kept. .env is gitignored.
set -euo pipefail

ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/.env"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

for var in KC_DB_PASSWORD KC_ADMIN_PASSWORD KC_BACKEND_CLIENT_SECRET; do
    if grep -qE "^${var}=.+" "$ENV_FILE"; then
        echo "kept      ${var}"
    else
        sed -i.bak "/^${var}=/d" "$ENV_FILE" && rm -f "$ENV_FILE.bak"
        echo "${var}=$(openssl rand -hex 24)" >> "$ENV_FILE"
        echo "generated ${var}"
    fi
done

echo
echo "Keycloak admin console: http://localhost:8180/admin  (user: admin, password: KC_ADMIN_PASSWORD in .env)"
