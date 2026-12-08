"""Scheduled paper/live trading on Alpaca.

Once a day (default 09:35 New York time) the bot, for each symbol:
  1. loads ~400 days of daily bars
  2. asks the strategy for its latest target position (1 long / 0 flat)
  3. buys with a bracket order (stop-loss + take-profit attached) or closes

Safety:
  * paper trading unless ALPACA_PAPER=false AND ALLOW_LIVE_TRADING=true
  * --dry-run logs decisions without sending any order
  * skips days the market is closed; halts on the max-drawdown rule
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

from simplebot.config import Settings
from simplebot.data import get_data, recent_start
from simplebot.risk import RiskManager
from simplebot.strategies.base import Strategy
from simplebot.tracker import PerformanceTracker

log = logging.getLogger(__name__)


class TradingBot:
    def __init__(
        self,
        strategy: Strategy,
        risk: RiskManager,
        settings: Settings,
        data_source: str = "alpaca",
        dry_run: bool = False,
        tracker: PerformanceTracker | None = None,
        client=None,
    ):
        self.strategy = strategy
        self.risk = risk
        self.settings = settings
        self.data_source = data_source
        self.dry_run = dry_run
        self.tracker = tracker or PerformanceTracker(settings.log_dir)
        self.halted = False
        self.client = client or self._make_client()

    def _make_client(self):
        if not (self.settings.alpaca_api_key and self.settings.alpaca_secret_key):
            raise RuntimeError("Set ALPACA_API_KEY and ALPACA_SECRET_KEY (paper keys) in .env")
        if not self.settings.alpaca_paper and not self.settings.allow_live_trading:
            raise RuntimeError(
                "ALPACA_PAPER=false but ALLOW_LIVE_TRADING is not true. Refusing to trade live."
            )
        from alpaca.trading.client import TradingClient

        paper = not self.settings.live
        log.warning("Alpaca client mode: %s", "PAPER" if paper else "*** LIVE MONEY ***")
        return TradingClient(
            self.settings.alpaca_api_key, self.settings.alpaca_secret_key, paper=paper
        )

    # ------------------------------------------------------------------ helpers
    def _positions(self) -> dict[str, float]:
        return {p.symbol: float(p.qty) for p in self.client.get_all_positions()}

    def _exposure(self) -> float:
        return sum(abs(float(p.market_value)) for p in self.client.get_all_positions())

    def target_for(self, symbol: str) -> tuple[int, float]:
        """Latest target position and last close for ``symbol``."""
        data = get_data(
            symbol,
            source=self.data_source,
            start=recent_start(),
            interval=self.settings.timeframe,
            api_key=self.settings.alpaca_api_key,
            secret_key=self.settings.alpaca_secret_key,
        )
        if len(data) <= self.strategy.warmup:
            raise ValueError(f"Only {len(data)} bars for {symbol}; strategy needs {self.strategy.warmup}")
        signals = self.strategy.generate_signals(data)
        return int(signals["signal"].iloc[-1]), float(signals["close"].iloc[-1])

    def _buy(self, symbol: str, qty: int, ref_price: float) -> None:
        stop = round(self.risk.stop_price(ref_price), 2)
        target = round(self.risk.target_price(ref_price), 2)
        info = {"ref_price": ref_price, "stop": stop, "target": target, "dry_run": self.dry_run}
        log.info("BUY %s x%d (stop %.2f, target %.2f)%s", symbol, qty, stop, target,
                 " [dry-run]" if self.dry_run else "")
        if not self.dry_run:
            from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
            from alpaca.trading.requests import (
                MarketOrderRequest,
                StopLossRequest,
                TakeProfitRequest,
            )

            order = self.client.submit_order(
                MarketOrderRequest(
                    symbol=symbol,
                    qty=qty,
                    side=OrderSide.BUY,
                    time_in_force=TimeInForce.DAY,
                    order_class=OrderClass.BRACKET,
                    stop_loss=StopLossRequest(stop_price=stop),
                    take_profit=TakeProfitRequest(limit_price=target),
                )
            )
            info["order_id"] = str(order.id)
        self.tracker.record_order(datetime.now(), symbol, "buy", qty, info)

    def _close(self, symbol: str, qty: float) -> None:
        log.info("CLOSE %s x%s%s", symbol, qty, " [dry-run]" if self.dry_run else "")
        if not self.dry_run:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest

            # Cancel this symbol's open bracket legs first, or they keep the
            # shares reserved and the close is rejected. Other symbols untouched.
            open_orders = self.client.get_orders(
                GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol], nested=True)
            )
            for order in open_orders:
                self.client.cancel_order_by_id(order.id)
            self.client.close_position(symbol)
        self.tracker.record_order(datetime.now(), symbol, "sell", qty, {"dry_run": self.dry_run})

    # ------------------------------------------------------------------ main step
    def run_once(self) -> None:
        clock = self.client.get_clock()
        if not clock.is_open:
            log.info("Market closed (next open %s), skipping", clock.next_open)
            return

        account = self.client.get_account()
        equity = float(account.equity)
        self.tracker.update_equity(datetime.now(), equity)
        peak = max(self.tracker.peak_equity(), equity)
        if self.risk.drawdown_breached(peak, equity):
            self.halted = True
            log.error("Max drawdown hit (peak %.2f, now %.2f). Not opening new positions.", peak, equity)

        positions = self._positions()
        for symbol in self.settings.symbols:
            try:
                target, price = self.target_for(symbol)
            except Exception:
                log.exception("Could not compute signal for %s", symbol)
                continue
            held = positions.get(symbol, 0.0)
            if target == 0 and held > 0:
                self._close(symbol, held)
            elif target == 1 and held == 0 and not self.halted:
                qty = self.risk.position_size(equity, price, self._exposure())
                if qty > 0:
                    self._buy(symbol, qty, price)
                else:
                    log.info("%s: signal long but no risk budget left", symbol)
            else:
                log.info("%s: target %d, holding %s — no action", symbol, target, held)

    def start(self, schedule_time: str = "09:35", run_now: bool = False) -> None:
        """Block forever, running once a day at ``schedule_time`` (container TZ)."""
        import schedule

        schedule.every().monday.at(schedule_time).do(self.run_once)
        schedule.every().tuesday.at(schedule_time).do(self.run_once)
        schedule.every().wednesday.at(schedule_time).do(self.run_once)
        schedule.every().thursday.at(schedule_time).do(self.run_once)
        schedule.every().friday.at(schedule_time).do(self.run_once)
        log.info("Scheduled weekdays at %s for %s", schedule_time, ", ".join(self.settings.symbols))
        if run_now:
            self.run_once()
        while True:
            schedule.run_pending()
            time.sleep(30)
