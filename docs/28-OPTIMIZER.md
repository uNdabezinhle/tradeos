# Backtest optimizer

`POST /api/v1/backtest/optimize/` searches a strategy's settings and then tests whether the winner is real or just lucky. App: Backtest tab → tune icon.

## Search

- Ranges come from the strategy's parameter schema (½× to 2× the default, 5 steps, within min/max), or pass your own: `"search": {"fast_period": [5, 8, 13], "slow_period": {"min": 20, "max": 60, "steps": 5}}`.
- `include_risk: true` adds stop-loss (2/3/5/8%) and take-profit (none/5/10/20%) as dimensions, so it also works with custom-rules strategies.
- Spaces no larger than `trials` (5–200, default 60) are searched exhaustively; bigger ones by seeded random sample. The default settings are always included as the baseline.
- Constraints: `min_trades` (default 10), optional `max_drawdown_pct`.
- Objectives: `total_return`, `sharpe`, `calmar` (return ÷ max drawdown).

## Overfitting checks

| Check | How | Bad sign |
|---|---|---|
| **PBO**, probability of backtest overfitting (Bailey et al., CSCV) | History is cut into 8 blocks. For all 70 ways of picking 4 as in-sample, see where the in-sample winner ranks on the other 4 | > 50%: the winner usually lands in the bottom half out of sample |
| **Walk-forward** on the top 8 | 4 rolling folds (70/30); choose in-sample, run blind out of sample | Lost money out of sample, or efficiency (OOS per bar ÷ IS per bar) < 0.3 |
| **Plateau** | Average score of settings one step away vs. the best | < 50%: a spike, not a plateau |

**Verdict:** `robust`, `fragile`, `likely_overfit` or `no_viable`, with the reasons. On random-walk (synthetic) prices the optimizer correctly answers *likely overfit*. The app's "Use" button opens the new-bot wizard with the best settings; it starts on the demo wallet as usual.

Everything is simulated. A robust verdict lowers the odds of an overfit; it doesn't promise profit.
