# Account risk guard & kill switch

Limits that apply across **all** of a user's bots, on top of each bot's own stop-loss / take-profit / drawdown settings. Configure under Settings → Risk guard, or with `GET|PATCH /api/v1/risk-guard/`.

| Setting | Effect |
|---|---|
| `scope` | `live` (default) or `all` (live + demo) |
| `daily_loss_limit_pct` / `daily_loss_limit_usd` | Today's loss across in-scope bots (equity now vs. last snapshot before local midnight, Africa/Johannesburg). The first limit reached trips the guard |
| `on_trip` | `block_entries` (default): no new entries until midnight; open trades keep their exits. `flatten`: every in-scope position is closed at market and the bots stopped |
| `max_exposure_usd` | An entry is refused if total open notional (\|qty\| × last mark) would go over it |
| `max_running_bots` | Starting another in-scope bot is refused |

The check runs after every tick (at most every 20 s per user, or straight away after a fill). A trip sends a `risk_guard` alert. Refused entries are logged as risk rejections starting `Account risk guard:`. **Exits are never blocked.**

## Kill switch

`POST /api/v1/ops/kill-switch/ {"flatten": false, "live_only": false}` stops the caller's bots (optionally closing positions first). Nothing can start or enter a trade until `POST /api/v1/risk-guard/release/`.

Fixed in this change: the kill switch used to pause beat dispatch for **every** user, and any user could resume it with `force`. Now only staff can stop everything (`{"global": true}`) and pause or resume the beat (`/api/v1/ops/beat/resume/` is staff-only).
