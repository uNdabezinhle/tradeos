# Design partner guide (Phase 1 — shadow only)

**Not financial advice.** Automated strategies can and do lose money. TRADΞOS does not guarantee returns.

## What you are testing

Shadow-mode tooling: configure strategies, see honest fills (spread + fees), watch risk controls, and backtest. **No live orders. No custody of funds.**

## 15-minute path

1. Open the app (or API). Register with email/password.
2. **Wallet → Seed demo cash** — bookkeeping only; not real money.
3. **+ New bot** — strategy → market → risk → **mode last** (keep SHADOW).
4. Allocate capital to the bot, then **Start**.
5. Open bot detail: equity curve, trade log with signal reasons, risk rejections.
6. **Backtest** tab — results always say **SIMULATED** and are not a forecast.
7. Optional: **Settings → Enrol TOTP** (required later for live).

## What we want to learn

- Did shadow runs for 30+ days change how you think about a strategy?
- Was mode labelling (SHADOW / SIMULATED) clear on every number?
- Where did risk rejections confuse or help you?
- What blocked you from starting a second bot?

## Hard lines we will not cross

- No guaranteed or projected returns in product or conversation
- No leaderboards by profit
- No live trading until legal review is complete

## Support

Email the founders with bot IDs and screenshots of anything that looked wrong on money paths (allocation, fills, risk vetoes).
