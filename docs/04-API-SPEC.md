# 04 — API Specification

**Owner:** Backend · **Review:** per change
**Base:** `https://api.tradeos.co.za/api/v1` · **Auth:** `Authorization: Bearer <access>`

## Conventions

- All monetary and quantity values are **strings**, not numbers. A float
  round-trip through JSON can lose precision on a balance.
- Timestamps are ISO 8601 with timezone.
- Errors return `{"detail": "..."}` or `{"field": ["..."]}`.
- Rate limits: 20/min anonymous, 240/min authenticated.

## Authentication

### `POST /auth/register/`
```json
{"email":"trader@example.co.za","password":"...","full_name":"...","country":"ZA"}
```
→ `201` user object. Creates a USDT cash account automatically.

### `POST /auth/login/`
```json
{"email":"...","password":"...","totp":"418902"}
```
→ `200 {"access":"...","refresh":"...","user":{...}}`
`totp` required only when the account has it enabled. On a missing code the
response is `400 {"totp":["Enter the 6-digit code from your authenticator app."]}`
— the client uses this to reveal the field.

Failed credentials return a deliberately vague message and never confirm
whether the email exists.

### `POST /auth/refresh/` → `{"refresh":"..."}` → `{"access":"..."}`
### `GET|PATCH /auth/me/` → user object
### `POST /auth/totp/enrol/` → `{"provisioning_uri":"otpauth://..."}`
### `POST /auth/totp/confirm/` → `{"code":"418902"}` → user object

### `GET|POST /auth/credentials/`
Venue API keys. `api_key` and `api_secret` are write-only; responses return
only `key_hint` (last 4 characters). Decrypted values never appear in any
response or log.

```json
{"venue":"binance","label":"main","api_key":"...","api_secret":"...","is_read_only":false}
```

## Wallet

### `GET /wallet/accounts/`
```json
[{"id":"...","type":"user_cash","asset":"USDT","label":"Main",
  "balance":"7600.00","allocated":"18000.00"}]
```
`balance` is derived by aggregating ledger entries — never a stored column.

### `POST /wallet/allocate/`
```json
{"bot_id":"...","amount":"1000.00"}
```
→ `200` bot object · `400` if the amount exceeds available balance.
Idempotent on an internally derived reference key.

## Bots

### `GET /bots/` · `POST /bots/` · `GET|PATCH|DELETE /bots/{id}/`

Create payload:
```json
{
  "name":"BTC trend follower",
  "venue":"binance", "symbol":"BTC/USDT", "interval":"1h",
  "strategy_key":"sma_crossover",
  "strategy_params":{"fast_period":50,"slow_period":200},
  "allocation":"10000.00",
  "max_position_pct":"25.00",
  "stop_loss_pct":"5.00",
  "take_profit_pct":null,
  "max_daily_loss_pct":"5.00",
  "execution_mode":"shadow"
}
```

**`execution_mode: "live"` additionally requires `"acknowledge_live_risk": true`.**
Without it the server returns `400` regardless of what the client displayed.
The client checkbox is a courtesy; this is the actual gate.

Response adds computed fields: `equity`, `position_quantity`,
`unrealised_pnl`, `realised_pnl`, `status`, `last_error`, `last_tick_at`.

### Controls

| Endpoint | Effect |
|---|---|
| `POST /bots/{id}/start/` | RUNNING. `400` if allocation is zero. Triggers an immediate first tick. |
| `POST /bots/{id}/pause/` | PAUSED. Position retained. |
| `POST /bots/{id}/stop/` | STOPPED. Position retained. |
| `POST /bots/{id}/liquidate/` | Closes the full position at market, then stops. |

### `GET /bots/{id}/trades/` — most recent 200
```json
[{"id":"...","symbol":"BTC/USDT","side":"buy","quantity":"0.14820",
  "price":"64102.55","fee":"9.50","fee_asset":"USDT",
  "signal_reason":"Fast SMA(50) crossed above slow SMA(200)",
  "execution_mode":"shadow","executed_at":"2026-07-14T08:00:00+02:00"}]
```
`signal_reason` is mandatory on every fill. A trade whose cause cannot be
explained is a defect.

### `GET /bots/{id}/equity/` — up to 500 snapshots, oldest first

### `GET /bots/{id}/analytics/?range=30d` — per-bot dashboard

`range`: `24h` · `7d` · `30d` (default) · `90d` · `all`. Built from equity
snapshots, trades and risk rejections; `simulated: true` for shadow bots.

| Block | Contents |
|---|---|
| `summary` | equity, period and since-start return/P&L, realised/unrealised, fees, buy-and-hold over the same window, peak, current and max drawdown, annualised volatility, Sharpe, Sortino |
| `position` | quantity, average entry, mark, exposure, capital deployed vs the position cap, SL/TP, drawdown limit, open round trip |
| `trades` | closed round trips (flat→flat, adds and scale-outs grouped, fees included): win rate, profit factor, avg win/loss, best/worst, expectancy, avg holding time, fills, turnover, 10 most recent round trips |
| `activity` | ticks, last tick, risk rejections and top reasons (numbers stripped so similar reasons group), last error |
| `equity_curve` | ≤300 points `{t, equity, drawdown_pct}` |
| `daily_pnl` | last 90 UTC days `{date, pnl}` |

### `GET /bots/compare/?range=30d` — all bots side by side

One row per bot (return, P&L, max drawdown, Sharpe, closed trades, win rate,
30-point `sparkline`) plus `limits` (tier, active shadow/live bots used vs
allowed).

### `POST /bots/{id}/duplicate/` — copy a bot's configuration

Creates a **draft shadow** bot with zero allocation and the same strategy,
params and risk settings (live mode is never copied). Optional body:
`name`, `symbol`, `interval`, `strategy_params`. Tier limits and param
validation apply → `201` bot object or `400`.

## Strategies

### `GET /strategies/`
```json
[{"key":"sma_crossover","display_name":"SMA Crossover",
  "param_schema":{"fast_period":{"type":"int","default":50,"min":2,"max":200}}}]
```
The client renders the parameter form from this schema. Adding a strategy
server-side requires no client release.

## Backtest (Phase 1)

### `POST /backtest/`
```json
{"strategy_key":"sma_crossover","strategy_params":{...},
 "symbol":"BTC/USDT","interval":"1h","from":"2025-01-01","to":"2026-01-01",
 "allocation":"10000.00","max_position_pct":"25.00","stop_loss_pct":"5.00"}
```
→ `202 {"task_id":"..."}` · poll `GET /backtest/{task_id}/`

```json
{"status":"complete","mode":"SIMULATED",
 "metrics":{"total_return_pct":"12.40","sharpe":"0.84","max_drawdown_pct":"18.20",
            "win_rate_pct":"46.70","trades":34,"fees_paid":"312.40"},
 "equity_curve":[...],
 "disclaimer":"Simulated results. Not indicative of future performance."}
```
The `mode` and `disclaimer` fields are mandatory in the response contract.

## Subscription (Phase 2)

`GET /subscription/` · `POST /subscription/checkout/` · `POST /subscription/cancel/`
· `POST /webhooks/paystack/` · `POST /webhooks/stripe/`

Webhooks verify provider signatures before processing. Tier limits are enforced
server-side on bot creation and start.

## WebSocket

### `wss://api.tradeos.co.za/ws/feed/?token=<access>`

The token rides in the query string because browsers cannot set headers on a
WebSocket handshake. This means it lands in access logs — hence the 30-minute
access token lifetime, and query strings must be scrubbed in production logging.

Server frames:
```json
{"type":"connected","authenticated":true}
{"type":"bot.tick","bot_id":"...","ts":1765230000,"equity":"11240.18","mark":"64210.5",
 "intent":"enter_long","allowed":true,"reason":"Fast SMA(10) crossed above slow SMA(30)",
 "candle_ts":1765227600,"fill":{"side":"buy","price":"64223.1","quantity":"0.0175"}}
```
`fill` is present only when an order was placed on that tick.

**Live view (per bot, opt-in).** Client frames:
`{"type":"subscribe","bot_id":"..."}` / `{"type":"unsubscribe","bot_id":"..."}`
(own bots only; at most 3 per connection; re-send after reconnecting). Server:

```json
{"type":"bot.snapshot","bot_id":"...","status":"running","interval":"1h",
 "next_tick_at":"...","position":{...},"candles":[{"t":..,"o":..,"h":..,"l":..,"c":..}],
 "equity":[{"t":"...","equity":"...","mark":"..."}],"trades":[{"t":"...","side":"buy",...}]}
{"type":"market.quote","bot_id":"...","symbol":"BTC/USDT","bid":"..","ask":"..","mid":"..","ts":..}
{"type":"error","bot_id":"...","code":"not_found|too_many_subscriptions|unauthenticated|quote_unavailable","detail":"..."}
```
Quotes come every ~3 s from the venue's public market data (cached ~2 s so
viewers share one upstream call); candles are closed bars only.

Bot state of record is still REST (ADR-007): the live view is display-only
market data plus tick notifications. Clients send only `ping`, `subscribe`
and `unsubscribe`; all mutations go through the authenticated REST API.

## Status codes

| Code | Meaning |
|---|---|
| 400 | Validation failure — includes missing `acknowledge_live_risk` |
| 401 | Missing or expired token — client attempts one silent refresh |
| 403 | Authenticated but not permitted (e.g. tier limit) |
| 429 | Rate limited |
| 502 | Venue unreachable — transient, safe to retry |
