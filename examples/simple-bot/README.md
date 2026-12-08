# simplebot: educational trading bot

A small, standalone Python trading bot. It is **separate from the TRADΞOS
platform** in `backend/`. Use it to learn the moving parts (data, strategies,
risk, backtesting, scheduled paper trading) without Django, Celery or a ledger.

> **Paper trading only by default.** Automated strategies can and do lose money.
> No strategy here has an edge, and backtests are not forecasts.

## Layout

```
simplebot/
  config.py        env-driven settings (.env)
  data.py          CSV / Yahoo / Alpaca loaders → one OHLCV format
  indicators.py    SMA, EMA, RSI, MACD, Bollinger, ATR (no look-ahead)
  strategies/      SMA crossover, RSI mean reversion, ML (educational)
  risk.py          position sizing, stop/target, drawdown breaker
  backtester.py    next-bar execution, costs, stops, gap fills
  metrics.py       CAGR, Sharpe, max drawdown, win rate, profit factor
  bot.py           scheduled Alpaca bot (bracket orders, dry-run)
  tracker.py       equity/trade logs, reports, charts
  portfolio.py     mean-variance optimiser
  sentiment.py     Alpha Vantage news + VADER (optional)
main.py            CLI: backtest | trade | optimize
sample_data/       SYNTHETIC CSVs for offline runs
tests/             pytest suite (no network)
```

## Quick start

```bash
cd examples/simple-bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q

# Offline backtest on synthetic data
python main.py backtest --data-source csv --csv-dir sample_data --symbols DEMO --strategy SMA --plot

# Real data (needs internet)
python main.py backtest --symbols AAPL MSFT --strategy RSI --start-date 2020-01-01 --plot
python main.py optimize --symbols AAPL MSFT GOOGL AMZN
```

Results go to `results/`: equity CSV, trades CSV, a PNG chart and `summary.json`.
Each run prints **buy-and-hold** for the same period. If the strategy doesn't
beat simply holding the asset after costs, it isn't adding anything.

## Paper trading

```bash
cp .env.example .env      # add Alpaca PAPER keys
python main.py trade --symbols AAPL MSFT --strategy SMA --dry-run --run-now   # decisions only
python main.py trade --symbols AAPL MSFT --strategy SMA                      # paper orders
```

The bot runs on weekdays at `--schedule-time` (default **09:35 New York**, so
set `TZ=America/New_York`). If the market is closed that day, it skips the run. It buys
with a **bracket order**, so the stop-loss and take-profit sit at Alpaca even if
the bot goes down. If equity falls `--max-drawdown` below its peak, it stops
opening new positions.

Live money needs **both** `ALPACA_PAPER=false` and `ALLOW_LIVE_TRADING=true`.
If only one is set, the bot refuses to start.

### Run it on EC2

```bash
scp -i key.pem examples/simple-bot/setup_ec2.sh ubuntu@<ip>:~
ssh -i key.pem ubuntu@<ip> './setup_ec2.sh'
```

This installs Docker, clones the repo, and runs the bot under systemd. To run the
full platform instead, see [`deploy/ec2`](../../deploy/ec2/README.md).

## Backtest rules (why the numbers are believable)

- A signal at bar *t* fills at the **open of bar t+1**. The backtest never trades on a close it couldn't have known.
- Commission (0.1 %) and slippage (0.05 %) are charged on every fill.
- If the stop and target both fall inside one bar, the **stop is assumed to hit first**.
  A gap through a level fills at the open.
- After a stop-out, the bot waits for the signal to reset before buying again.
- Indicators are tested to give identical values whether or not future rows exist.

## About the ML strategy

`--strategy ML` trains a random forest on the first 60 % of the data and only
trades the remaining 40 %. On the sample data it gets about **72 % accuracy in-sample
and about 49 % out-of-sample**. That gap is the lesson: a model that looks great
on the data it trained on can be a coin flip on new data. The original tutorial
version trained and traded on the same rows, which hid this.

TRADΞOS deliberately doesn't ship "AI" strategies (see
`docs/02-PRODUCT-BACKLOG.md`, Deferred). This one stays in `examples/`.
