# TradingView webhooks

Run a bot from TradingView alerts (Pine strategies or indicator alerts).

1. Create a bot with the **TradingView alerts** strategy (`strategy_key: "tradingview"`). Turn on shorts (futures venue) if your alerts go short.
2. On the bot page, **Create URL** (or `POST /api/v1/bots/<id>/webhook/`). The secret URL is shown once; only its SHA-256 is stored. **New URL** rotates it, **Turn off** disables it.
3. In TradingView: create alert → Notifications → Webhook URL = the URL; Message = the template, e.g. `{"action": "{{strategy.order.action}}", "comment": "{{strategy.order.comment}}", "id": "{{strategy.order.id}}-{{timenow}}"}`.

## Messages

JSON or a bare word. `action` is required:

| Action | Flat | Long | Short |
|---|---|---|---|
| `buy` / `long` | open long | add (within the position cap) | cover, then open long |
| `sell` | open short (if shorts on), otherwise ignored | close | — |
| `short` | open short | close, then open short | add |
| `cover` | ignored | ignored | close |
| `exit` / `close` / `flat` | ignored | close | close |

Optional: `size_pct` (1–100% of the remaining position cap), `comment` (shown in the trade reason), `id` (duplicate ids are rejected with 409).

## Safety

- Alerts go through the same checks as strategy signals: position cap, drawdown limit, the account risk guard and kill switch, demo-first (a demo bot trades the demo wallet). Stop-loss, take-profit and max hold still run on every tick.
- At most 60 alerts per bot per hour (429 above that). Alerts to a paused or stopped bot are recorded and ignored.
- Each alert gets its own order ID, so repeats can't double-fill. Without DEBUG, the order runs in Celery straight after the 202 answer, waiting for any running tick of that bot first.
- `TRADINGVIEW_ENFORCE_IPS=True` accepts only TradingView's published IPs. This needs the real client IP to reach Django (configure the proxy to pass it through).
- Set `PUBLIC_BASE_URL=https://tradeos.ndb.de5.net` so the URL shown is complete.
