# Leaderboard & competitions

Demo trading contests: everyone starts with the same simulated balance, on the same venue, with real prices and simulated fills. **No money is staked or won.** Rankings are for fun and learning, which keeps contests clear of gambling and investment-scheme rules.

## Running one (staff)

`POST /api/v1/competitions/` (or Django admin) with `name`, `starts_at`, `ends_at` (at least an hour), optional `description`, `venue` (default `binance` shadow), `symbols` / `intervals` allow-lists, `starting_balance` (10 000), `metric` (`return` or `calmar` = return ÷ max drawdown), `min_trades` to be ranked (3), `max_entries` (500).

## Entering (users)

`POST /api/v1/competitions/<id>/join/` with a public `nickname`, `symbol`, and a strategy: `preset`, `custom_strategy_id` (no-code builder), or `strategy_key` + `strategy_params`. Optional `reveal_strategy`. TradingView-driven bots can't enter.

- Each entry gets its own demo bot with the contest balance (not wallet money). Strategy, risk settings, symbol and allocation are locked. It can't be listed on the marketplace, funded from the wallet or promoted to live.
- You can leave (which deletes the bot) only before the start.

## Lifecycle

A beat task (`competitions.tasks.advance_competitions`, every 2 min) starts every entrant's bot at `starts_at`, sends a start alert, and at `ends_at` closes all positions, stops the bots, freezes the final standings, records each entry's rank and sends results.

## Leaderboard

`GET /api/v1/competitions/<id>/` returns standings with nickname, pair, interval, return %, max drawdown, trades, and strategy only if revealed. No emails. Entries below `min_trades` are listed unranked. In the app: Community → Contests.
