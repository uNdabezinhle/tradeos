# Alerts & notifications

Every alert lands in the in-app inbox (bell on the Portfolio screen, plus a live snackbar over the WebSocket). Users can also send alerts to **email** and **Telegram** and choose which events go where.

| Kind | Fires when | Email default | Telegram default |
|---|---|---|---|
| `fill` | Any trade fills (demo or live) | off | on |
| `risk_exit` | Stop-loss, take-profit, liquidation guard, time exit, account risk guard | on | on |
| `bot_error` | Bot status becomes ERROR (deduped for 30 min) | on | on |
| `demotion` | A live bot is moved back to demo | on | on |
| `risk_guard` | Account-wide risk limit hit | on | on |
| `payout` | Commission accrued or paid (creator and copier) | on | on |
| `wallet` | Top-up credited/failed, withdrawal paid/failed/rejected | on | on |

The triggers are Django signals on `Trade`, `Bot`, `CommissionCharge`, `Deposit` and `Withdrawal` (`notifications/signals.py`), so trading code has no alert calls in it, and a failing alert can never break a trade. Delivery runs in a Celery task with retries (inline in DEBUG/tests).

## API (`/api/v1/notifications/`)

- `GET /` — latest 100 plus `unread` count (`?unread=1`, `?kind=fill`)
- `POST /read/` — `{ids: [...]}` or everything
- `GET|PATCH /preferences/` — `email_enabled`, `telegram_enabled`, `events: {email: {fill: true}, telegram: {...}}` (partial updates merge); returns `effective` per channel
- `POST /telegram/link/` → `{code, url}`; the user taps Start in Telegram (`/start <code>`, single use)
- `POST /telegram/unlink/`, `POST /test/` (10/hour)

## Server setup

- **Email:** `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`. Default is the console backend (emails are just logged).
- **Telegram:** create a bot with @BotFather, set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` and a random `TELEGRAM_WEBHOOK_SECRET`, then register the webhook:
  `https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://tradeos.ndb.de5.net/api/v1/notifications/telegram/webhook/<SECRET>/&secret_token=<SECRET>`
