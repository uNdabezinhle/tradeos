# No-code strategy builder

Users build their own strategy from indicator conditions combined with ALL (AND) / ANY (OR). It's stored as an ordinary strategy (`strategy_key = "custom_rules"`, rules in `strategy_params.rules`), so the engine, backtests, walk-forward, demo-first graduation, the risk guard and the marketplace all work with it unchanged.

## Rules

```json
{
  "long_entry":  {"all": [{"left": {"ind": "ema", "period": 50}, "op": "crosses_above", "right": {"ind": "ema", "period": 200}},
                          {"left": {"ind": "rsi", "period": 14}, "op": "<", "right": {"value": 70}}]},
  "long_exit":   {"any": [{"left": {"ind": "close"}, "op": "<", "right": {"ind": "lowest", "period": 10, "offset": 1}}]},
  "short_entry": {...}, "short_exit": {...}
}
```

- **Indicators:** close, open, high, low, volume, SMA, EMA, RSI, Bollinger upper/middle/lower, MACD / signal / histogram, ATR, highest high, lowest low, rate of change, stochastic %K. Any indicator can look back `offset` bars (0–50).
- **Comparisons:** `>`, `<`, `>=`, `<=`, `crosses_above`, `crosses_below`, `rising` / `falling` for N bars.
- **Limits:** 20 conditions, groups nested up to 3 deep, periods up to 200.
- **Signals:** entry rule true → enter; exit rule true → exit; both true → hold. Conditions that need more history than is available count as not met. Stop-loss, take-profit and max-hold still apply on top.

## API

- `GET /api/v1/rules/` — indicator catalogue, comparisons, limits, three templates
- `POST /api/v1/rules/validate/ {rules}` → cleaned rules + plain-English `explain`
- `/api/v1/custom-strategies/` — CRUD for saved strategies (50 per user)
- `POST /api/v1/bots/ {..., "custom_strategy_id": "<id>"}` copies the saved rules into the new bot. Later edits to the saved strategy don't change existing bots.
- Backtest: `POST /api/v1/backtest/ {"strategy_key": "custom_rules", "strategy_params": {"rules": {...}}, ...}`

## Sharing

A custom-rules bot can be published to the marketplace like any other. Private listings hide the rules. Signal reasons are redacted for copiers: indicator settings, thresholds and bar offsets are stripped ("RSI(14) < 30" → "RSI < N").

## App

Backtest tab → **Strategy builder** (or "Build your own strategy" in the new-bot wizard). Start from a template or from scratch, add conditions per section, check the rules, backtest the last 500 bars, save, then create a bot from it.
