# Demo-first bots and graduation

Every new bot trades the **demo wallet** first: shadow mode, so live prices, simulated fills and simulated money. A bot reaches the user's real exchange account only through promotion, and promotion takes two things: the demo record passes every check, and the user approves it.

> No track record guarantees future profit. The checks only filter out bots that have not shown an edge after fees in demo.

## Graduation checks

The window starts at `Bot.demo_since`, which is set when the bot is created and reset when it is demoted. Defaults, overridable with `settings.GRADUATION_CRITERIA`:

| Check | Default |
|---|---|
| Days in demo | ≥ 14 |
| Completed round trips | ≥ 20 |
| Net return after fees | > 0% |
| Profit factor (gross wins / gross losses) | ≥ 1.2 |
| Worst drawdown | ≤ 10% |
| Beat buy-and-hold over the same window | required |

## API

- `GET /api/v1/bots/{id}/graduation/` returns the checklist plus `eligible`, `blockers` and `can_promote`. Blockers include live trading being switched off on the server, live gates (MFA, venue credentials, the legal gate), a paper venue, or an open demo position.
- `POST /api/v1/bots/{id}/promote/` takes `{"acknowledge_live_risk": true}`. It returns 409 if the bot is not eligible and 403 if something blocks it. A promoted bot is **paused**; the user starts it.
- `POST /api/v1/bots/{id}/demote/` sends a flat live bot back to demo.
- `POST /api/v1/bots/` and `PATCH` with `execution_mode: "live"` are rejected. Live is reachable only through promotion.

## Live probation

After each tick, the engine checks a live bot's drawdown since `graduated_at`. Above `live_max_drawdown_pct` (default 5%), the position is liquidated, and the bot is paused and moved back to demo with `demotion_reason` set. If liquidation fails, the bot stays in live mode with status `error`, so nobody mistakes a real open position for demo.
