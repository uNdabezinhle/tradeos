# 16 — Keycloak authentication & account management

TRADΞOS can authenticate users with **Keycloak** (OIDC) as a *TRADΞOS ID*.
It runs **side by side** with the original Django email/password/TOTP login,
so existing users can move over gradually. Once everyone has moved, the old
login is switched off with one flag.

## Components

| Piece | Where | What it does |
|---|---|---|
| Realm | `keycloak/realm-tradeos.json` | Realm `tradeos`, password policy, brute-force protection, TOTP policy, two clients |
| `tradeos-app` client | realm | **Public** client: authorization code + **PKCE (S256)** only. Adds the `tradeos-api` audience to access tokens |
| `tradeos-backend` client | realm | **Confidential** service account (`view-users`, `query-users`, `manage-users`) for in-app account management. Direct grant is enabled **only** so the API can re-check a user's current password |
| Token auth | `backend/accounts/keycloak.py` | Verifies RS256 tokens against the realm JWKS (cached 5 min): issuer, audience, expiry, `typ=Bearer` |
| Admin client | `backend/accounts/keycloak_admin.py` | Service-account calls, always scoped to the caller's token `sub` |
| Account API | `backend/accounts/account_views.py` | `/api/v1/account/*` (below) |
| App | `app/lib/services/oidc.dart`, `screens/account_screen.dart` | PKCE sign-in on web/mobile/desktop; in-app account screens |

## Run it locally

```bash
./scripts/keycloak_dev_secrets.sh      # random secrets into ./.env (gitignored)
docker compose -f docker-compose.yml -f docker-compose.keycloak.yml up --build

# App (web) on port 3000, which the realm allows as a redirect origin
cd app && flutter run -d chrome --web-port 3000
```

- Keycloak: <http://localhost:8180> (admin console `/admin`, user `admin`,
  password = `KC_ADMIN_PASSWORD` in `.env`)
- The login screen shows **Sign in with TRADΞOS ID** / **Create a TRADΞOS ID**
  when `GET /api/v1/auth/config/` reports Keycloak enabled.

Redirect URIs in the realm: `tradeos://callback` (Android/iOS/macOS),
`http://localhost:3000/*` (web + Windows/Linux loopback). Add your real web
origin before deploying anywhere else.

## How users are matched

On the first request with a Keycloak token the API finds the local user:

1. **Already linked**: `User.keycloak_sub == token.sub`.
2. **Existing account, same email**: linked **only if the email is verified**
   in Keycloak (`email_verified=true`). An unverified address gets a 403
   asking the user to verify it, so nobody can take over an account by
   registering its email.
3. **New**: a local user is created with an unusable password, plus wallet
   and subscription (same as `/auth/register/`).

Each link and provision is written to `ControlAuditLog`.

## Account API (Keycloak sessions only)

| Method & path | Notes |
|---|---|
| `GET /api/v1/account/profile/` | Email, verified flag, names, MFA status |
| `PATCH /api/v1/account/profile/` | `first_name`, `last_name`; `email` needs `current_password` and resets verification |
| `POST /api/v1/account/password/` | `current_password`, `new_password`; Keycloak enforces the realm password policy |
| `GET /api/v1/account/mfa/` | `otp`, `recovery_codes`, `security_key`, plus the `kc_action` names to enrol |
| `POST /api/v1/account/mfa/otp/remove/` | Needs `current_password`; blocked while live trading is on; also removes recovery codes |
| `GET /api/v1/account/sessions/` | Signed-in devices (`current` marks this one) |
| `DELETE /api/v1/account/sessions/{id}/` | Only the caller's own sessions |
| `POST /api/v1/account/sessions/logout-all/` | Signs out every device |

Sensitive calls use the `account_sensitive` throttle (10/min per user).
Legacy-token requests to these endpoints get 403: users manage a TRADΞOS ID
only from a TRADΞOS ID session.

**Adding an authenticator or recovery codes** can't be done over Keycloak's
Admin API (Keycloak registers them only during a login flow). The app runs an
*application-initiated action* (`kc_action=CONFIGURE_TOTP` or
`CONFIGURE_RECOVERY_AUTHN_CODES`) in the browser, then reloads the account
screen.

## Live trading and deletion

- `POST /api/v1/auth/live/enable/` checks the user's Keycloak **OTP
  credential** live (and syncs `totp_enabled`). The platform gates are unchanged.
- `POST /api/v1/auth/me/delete/` deletes the Keycloak identity **first**. If
  that fails, nothing local changes (502), so the POPIA deletion can't end
  up half done.

## Migration plan

1. **Side by side** (`KEYCLOAK_ENABLED=True`, `LEGACY_AUTH_ENABLED=True`):
   new users register a TRADΞOS ID; existing users sign in with a TRADΞOS ID
   using the same, verified, email and are linked automatically.
2. **Nudge**: once SMTP is configured, turn on `verifyEmail` in the realm so
   self-registered emails are verified (needed for linking).
3. **Cut over** (`LEGACY_AUTH_ENABLED=False`): `/auth/login/`,
   `/auth/register/`, `/auth/refresh/` and legacy TOTP answer **410**
   `use_keycloak`; old tokens stop working; the app shows only the TRADΞOS ID
   buttons.
4. Later: drop `totp_secret` / `totp_recovery_hashes` once no legacy
   accounts remain.

## Before staging/production

- Run Keycloak with `start` (not `start-dev`) behind TLS, with a real
  `KC_HOSTNAME`. Set `KEYCLOAK_PUBLIC_URL` (token issuer) and
  `KEYCLOAK_SERVER_URL` (internal) to match.
- Configure SMTP and enable `verifyEmail`.
- Replace the localhost redirect URIs with real origins.
- Budget about 512 MB+ RAM for Keycloak (heap is capped at 512 MB in the
  overlay); a t4g.small running the whole stack plus Keycloak is tight.
- Back up the Keycloak database alongside the app database.

## Settings

| Env var | Default | Meaning |
|---|---|---|
| `KEYCLOAK_ENABLED` | `False` | Accept Keycloak tokens |
| `LEGACY_AUTH_ENABLED` | `True` | Accept the old Django JWT login |
| `KEYCLOAK_SERVER_URL` | `http://localhost:8180` | Internal URL for JWKS and the Admin API |
| `KEYCLOAK_PUBLIC_URL` | = server URL | Public URL; token `iss` = `<public>/realms/<realm>` |
| `KEYCLOAK_REALM` | `tradeos` | |
| `KEYCLOAK_AUDIENCE` | `tradeos-api` | Required `aud` |
| `KEYCLOAK_APP_CLIENT_ID` | `tradeos-app` | Sent to the app |
| `KEYCLOAK_ADMIN_CLIENT_ID` / `_SECRET` | `tradeos-backend` / — | Service account |
