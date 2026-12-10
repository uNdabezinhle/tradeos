# Community pools (societies and public pools)

Many members fund **one bot** and own **units** of it, the way a unit trust or a stokvel investment club does. Profit and loss are shared by **equity**: each member's slice equals their share of the units.

## How the money works
- **Value per unit (NAV/unit)** = pool equity ÷ units outstanding. The pool starts at 1.00. Equity is the bot's allocation plus realised and unrealised P&L at the latest price.
- **Contributing** buys units at the current value per unit. **Withdrawing** sells them back at the same price. Joining late is therefore fair: someone joining after a 20% gain pays 1.20 per unit, and earlier members keep their gain.
- **Dealing** (`instant` (demo only), `daily`, `weekly`): contributions and withdrawals are priced together at each dealing, so nobody trades on stale prices. Contributions wait in an escrow account until then and can be cancelled. Withdrawals wait if the cash is tied up as margin in open positions.
- **Manager fee:** an optional performance fee (0–30%) on gains above the pool's **high-water mark**. It's paid in cash to the manager at dealing and never charged twice on the same gain.
- **Ledger:** every movement is a balanced double-entry posting: member cash, pool escrow, the pool's trading account, and trading P&L booked at each dealing. Members can read the full transaction list.

## Kinds
- **Society:** invite-only, joined with the manager's invite code. Invisible to everyone else.
- **Public:** listed for any user to join.

## Safety and governance
- **Loss limit:** if the value per unit falls `max_loss_pct` below its peak, trading pauses and a *resume* vote opens automatically. Withdrawals stay open.
- **Votes weighted by units:** pause, resume, change strategy or settings, change risk limits, change the fee, or wind up. A vote passes with **more than** the pool's threshold of all units (default 50%, a strict majority) and fails once that's out of reach. Votes expire after `POOLS_VOTE_DAYS` (default 3).
- **The manager** can pull an emergency pause any time; resuming needs a vote. The pool's bot can't be edited, funded or defunded directly, listed on the marketplace, or promoted to live.
- **Wind-up:** closes positions, pays every member out at the final value, and refunds pending contributions.

## Real money is off
Pooling other people's money for trading is regulated. In South Africa it falls under the Collective Investment Schemes Control Act (CISCA) and needs FSCA approval; crypto isn't yet allowed in local CIS portfolios. Pools run on **demo money** only. Promotion is blocked unless both `POOLS_LIVE_ENABLED` and `LEGAL_LIVE_APPROVED` are set, which should happen only after legal sign-off.

## API
`/api/v1/pools/`:
- `GET` lists pools; `POST` creates one with `{name, kind, dealing, min_contribution, max_members, performance_fee_pct, max_loss_pct, vote_threshold_pct, initial_contribution, bot: {venue, symbol, preset | strategy fields}}`.
- `{id}/`: `GET` and `PATCH` (description, open/closed, max members).
- `{id}/contribute/`, `withdraw/`, `cancel/`, `deal/` (manager), `pause/` (manager), `transactions/`, `proposals/`, `proposals/{pid}/vote/`.
- `join/{invite_code}/` previews a society.

Celery runs `pools.tasks.process_due_dealings` hourly: due dealings, loss limits and vote expiry.
