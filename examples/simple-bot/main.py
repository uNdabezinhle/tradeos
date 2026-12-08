"""simplebot command line.

  python main.py backtest --symbols AAPL --strategy SMA --plot
  python main.py backtest --data-source csv --csv-dir sample_data --symbols DEMO
  python main.py trade --symbols AAPL MSFT --strategy RSI --dry-run --run-now
  python main.py optimize --symbols AAPL MSFT GOOGL AMZN
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

from simplebot.backtester import Backtester
from simplebot.config import get_settings
from simplebot.data import get_data
from simplebot.metrics import format_metrics
from simplebot.risk import RiskManager
from simplebot.strategies import STRATEGIES, build_strategy

log = logging.getLogger("simplebot")


def setup_logging(log_dir: str) -> None:
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(Path(log_dir) / "bot.log")],
    )


def strategy_from_args(args) -> object:
    name = args.strategy.upper()
    if name == "SMA":
        return build_strategy(name, short_window=args.sma_short, long_window=args.sma_long)
    if name == "RSI":
        return build_strategy(
            name, rsi_period=args.rsi_period, oversold=args.rsi_oversold, overbought=args.rsi_overbought
        )
    return build_strategy(
        name,
        model_path=Path(get_settings().model_dir) / "rf_model.joblib",
        retrain=args.retrain,
        prediction_threshold=args.ml_threshold,
    )


def risk_from_args(args) -> RiskManager:
    return RiskManager(
        max_position_size=args.max_position,
        max_total_position=args.max_total_position,
        risk_per_trade=args.risk_per_trade,
        stop_loss_pct=args.stop_loss,
        take_profit_pct=args.take_profit,
        max_drawdown=args.max_drawdown,
    )


def load(args, symbol: str) -> pd.DataFrame:
    s = get_settings()
    return get_data(
        symbol,
        source=args.data_source,
        start=args.start_date,
        end=args.end_date,
        interval=args.timeframe,
        csv_dir=args.csv_dir,
        api_key=s.alpaca_api_key,
        secret_key=s.alpaca_secret_key,
    )


# --------------------------------------------------------------------- commands
def cmd_backtest(args) -> dict:
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    for symbol in args.symbols:
        data = load(args, symbol)
        strategy = strategy_from_args(args)
        bt = Backtester(
            strategy, risk_from_args(args), initial_capital=args.capital,
            commission=args.commission, slippage=args.slippage,
        )
        res = bt.run(data)
        print(f"\n=== {symbol} | {strategy!r} ===\n{format_metrics(res.metrics)}")
        if args.strategy.upper() == "ML":
            print(f"  (model trained to {strategy.train_end}; only later bars are traded)")
        res.equity.to_csv(out_dir / f"{symbol}_equity.csv")
        pd.DataFrame([vars(t) | {"pnl": t.pnl} for t in res.trades]).to_csv(
            out_dir / f"{symbol}_trades.csv", index=False
        )
        if args.plot:
            from simplebot.tracker import plot_equity

            path = plot_equity(res.equity["total"], out_dir / f"{symbol}_equity.png", f"{symbol} — {strategy.name}")
            print(f"  chart: {path}")
        results[symbol] = res.metrics
    (out_dir / "summary.json").write_text(json.dumps(results, indent=2, default=str))
    print(f"\nResults written to {out_dir}/")
    return results


def cmd_trade(args) -> None:
    from simplebot.bot import TradingBot

    settings = replace(get_settings(), symbols=[s.upper() for s in args.symbols])
    bot = TradingBot(
        strategy_from_args(args), risk_from_args(args), settings,
        data_source=args.data_source, dry_run=args.dry_run,
    )
    try:
        bot.start(schedule_time=args.schedule_time, run_now=args.run_now)
    except KeyboardInterrupt:
        log.info("Stopping")
        print(bot.tracker.report(Path(settings.log_dir) / "trading_report.txt"))
        bot.tracker.plot(Path(settings.log_dir) / "equity_curve.png")


def cmd_optimize(args) -> dict:
    from simplebot.portfolio import PortfolioOptimizer

    closes = pd.DataFrame({s: load(args, s)["close"] for s in args.symbols}).dropna()
    max_weight = max(args.max_weight, 1 / len(args.symbols))  # must allow full investment
    opt = PortfolioOptimizer(risk_free_rate=args.risk_free, max_weight=max_weight)
    rets = opt.returns(closes)
    out = {"max_sharpe": opt.max_sharpe(rets), "min_volatility": opt.min_volatility(rets)}
    for name, p in out.items():
        print(f"\n{name}: return {p['return']:.2%}, vol {p['volatility']:.2%}, Sharpe {p['sharpe_ratio']:.2f}")
        for sym, w in p["weights"].items():
            print(f"  {sym:<8} {w:7.2%}")
    print("\nHistorical estimates only — not a forecast.")
    return out


# --------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    s = get_settings()
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--symbols", nargs="+", default=s.symbols)
    common.add_argument("--timeframe", default=s.timeframe, choices=["1d", "1h"])
    common.add_argument("--data-source", default="yahoo", choices=["yahoo", "alpaca", "csv"])
    common.add_argument("--csv-dir", help="Folder with <SYMBOL>.csv files (for --data-source csv)")
    common.add_argument("--start-date", default="2020-01-01")
    common.add_argument("--end-date", default=None)

    strat = argparse.ArgumentParser(add_help=False)
    strat.add_argument("--strategy", default=s.strategy, type=str.upper, choices=sorted(STRATEGIES))
    strat.add_argument("--sma-short", type=int, default=20)
    strat.add_argument("--sma-long", type=int, default=50)
    strat.add_argument("--rsi-period", type=int, default=14)
    strat.add_argument("--rsi-oversold", type=float, default=30)
    strat.add_argument("--rsi-overbought", type=float, default=70)
    strat.add_argument("--ml-threshold", type=float, default=0.55)
    strat.add_argument("--retrain", action="store_true", help="ML: ignore any saved model")
    strat.add_argument("--max-position", type=float, default=0.10)
    strat.add_argument("--max-total-position", type=float, default=0.30)
    strat.add_argument("--risk-per-trade", type=float, default=0.01)
    strat.add_argument("--stop-loss", type=float, default=0.02)
    strat.add_argument("--take-profit", type=float, default=0.04)
    strat.add_argument("--max-drawdown", type=float, default=0.25)

    p = argparse.ArgumentParser(description="simplebot — educational trading bot")
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser("backtest", parents=[common, strat], help="Backtest on historical data")
    b.add_argument("--capital", type=float, default=10_000)
    b.add_argument("--commission", type=float, default=0.001)
    b.add_argument("--slippage", type=float, default=0.0005)
    b.add_argument("--output-dir", default="results")
    b.add_argument("--plot", action="store_true")
    b.set_defaults(func=cmd_backtest)

    t = sub.add_parser("trade", parents=[common, strat], help="Run the scheduled paper bot")
    t.set_defaults(data_source="alpaca")
    t.add_argument("--schedule-time", default="09:35", help="HH:MM in the container's TZ")
    t.add_argument("--dry-run", action="store_true", help="Log decisions, send no orders")
    t.add_argument("--run-now", action="store_true", help="Also run once immediately")
    t.set_defaults(func=cmd_trade)

    o = sub.add_parser("optimize", parents=[common], help="Mean-variance portfolio weights")
    o.add_argument("--risk-free", type=float, default=0.02)
    o.add_argument("--max-weight", type=float, default=0.4)
    o.set_defaults(func=cmd_optimize)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    setup_logging(get_settings().log_dir)
    args.func(args)


if __name__ == "__main__":
    main()
