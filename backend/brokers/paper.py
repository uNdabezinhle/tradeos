"""
Internal paper matching engine.

Prices: with a `market_data` adapter (registry wires Binance public data for
USDT pairs, see PAPER_MARKET_DATA) quotes and candles are real; otherwise, or
when the feed fails, a fixed synthetic price is used (local dev / tests).

Fill model is deliberately pessimistic (FR-037):
- Buys at ask, sells at bid (never mid)
- Square-root market impact scaled to order size
- Realistic taker fees
"""

from __future__ import annotations

import logging
import math
import time
from decimal import Decimal

from brokers.base import (
    BrokerAdapter,
    BrokerError,
    Candle,
    OrderResult,
    OrderSide,
    OrderType,
    Quote,
    SymbolSpec,
)

log = logging.getLogger(__name__)

# Default taker fee by asset class (crypto)
DEFAULT_TAKER_FEE = Decimal("0.001")  # 10 bps


IMPACT_REFERENCE_NOTIONAL = Decimal("100000")


class PaperBroker(BrokerAdapter):
    venue = "paper"

    def __init__(
        self,
        *,
        quotes: dict[str, Quote] | None = None,
        candles: dict[str, list[Candle]] | None = None,
        fee_rate: Decimal = DEFAULT_TAKER_FEE,
        impact_coefficient: Decimal = Decimal("0.0001"),
        market_data: BrokerAdapter | None = None,
    ):
        self._market_data = market_data
        self._quotes = quotes or {}
        self._candles = candles or {}
        self._fee_rate = fee_rate
        self._impact = impact_coefficient
        self._orders: dict[str, OrderResult] = {}
        self._balances: dict[str, Decimal] = {"USDT": Decimal("100000")}
        from brokers.markets import markets_for

        self._specs = {m.symbol: m.spec() for m in markets_for("paper")}

    def set_quote(self, quote: Quote) -> None:
        self._quotes[quote.symbol] = quote

    def set_candles(self, symbol: str, candles: list[Candle]) -> None:
        self._candles[symbol] = candles

    async def get_symbols(self) -> list[SymbolSpec]:
        return list(self._specs.values())

    def _real_feed(self, symbol: str) -> bool:
        return self._market_data is not None and symbol.upper().endswith("/USDT")

    async def get_quote(self, symbol: str) -> Quote:
        if symbol not in self._quotes and self._real_feed(symbol):
            try:
                q = await self._market_data.get_quote(symbol)
                if q.bid <= q.ask:
                    return q
            except Exception as exc:  # network / venue hiccup → synthetic
                log.warning("paper market data quote failed for %s: %s", symbol, exc)
        if symbol not in self._quotes:
            # Synthetic default for local/dev
            from brokers.markets import reference_price

            mid = reference_price(symbol) or (
                Decimal("50000") if symbol.startswith("BTC") else Decimal("3000")
            )
            spread = mid * Decimal("0.0002")
            q = Quote(
                symbol=symbol,
                bid=mid - spread / 2,
                ask=mid + spread / 2,
                ts=int(time.time()),
            )
            self._quotes[symbol] = q
        q = self._quotes[symbol]
        if q.bid > q.ask:
            raise BrokerError("Malformed quote: bid > ask")
        return q

    async def get_candles(
        self, symbol: str, interval: str, limit: int = 200
    ) -> list[Candle]:
        series = self._candles.get(symbol, [])
        if not series and self._real_feed(symbol):
            try:
                series = await self._market_data.get_candles(symbol, interval, limit)
            except Exception as exc:
                log.warning("paper market data candles failed for %s: %s", symbol, exc)
                series = []
        if not series:
            # Generate flat synthetic series for warmup
            q = await self.get_quote(symbol)
            mid = q.mid
            now = int(time.time())
            series = [
                Candle(
                    open=mid,
                    high=mid,
                    low=mid,
                    close=mid,
                    volume=Decimal("1"),
                    ts=now - (limit - i) * 3600,
                )
                for i in range(limit)
            ]
        return series[-limit:]

    async def aclose(self) -> None:
        if self._market_data is not None and hasattr(self._market_data, "aclose"):
            await self._market_data.aclose()

    async def get_balances(self) -> dict[str, Decimal]:
        return dict(self._balances)

    def _fill_price(self, side: OrderSide, quote: Quote, quantity: Decimal) -> Decimal:
        """Never better than the touch. Impact increases with size."""
        # Participation vs a reference notional of 100k quote currency, so the
        # impact is the same per dollar whether a unit is 1 BTC, 1 PEPE or 1 EUR
        # (a per-unit measure made 1,000 EUR or 1M PEPE look like huge orders).
        notional = quantity * quote.mid
        participation = notional / IMPACT_REFERENCE_NOTIONAL
        impact = self._impact * Decimal(str(math.sqrt(float(max(participation, Decimal("0"))))))
        if side == OrderSide.BUY:
            # Buy at ask or worse
            price = quote.ask * (Decimal("1") + impact)
            if price < quote.ask:
                price = quote.ask
            return price
        # Sell at bid or worse
        price = quote.bid * (Decimal("1") - impact)
        if price > quote.bid:
            price = quote.bid
        return price

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        # Idempotency: same client_order_id returns original
        if client_order_id in self._orders:
            return self._orders[client_order_id]

        spec = self._specs.get(symbol) or SymbolSpec(
            symbol=symbol,
            base=symbol.split("/")[0],
            quote=symbol.split("/")[-1] if "/" in symbol else "USDT",
            min_quantity=Decimal("0.0001"),
            step_size=Decimal("0.0001"),
            min_notional=Decimal("5"),
        )
        quote = await self.get_quote(symbol)
        ref_price = quote.ask if side == OrderSide.BUY else quote.bid
        qty = self.enforce_rules(spec, quantity, ref_price)
        price = self._fill_price(side, quote, qty)
        fee = (qty * price * self._fee_rate).quantize(Decimal("0.00000001"))

        result = OrderResult(
            client_order_id=client_order_id,
            venue_order_id=f"paper-{client_order_id}",
            symbol=symbol,
            side=side,
            quantity=qty,
            price=price,
            fee=fee,
            fee_asset=spec.quote,
            status="filled",
            raw={"mode": "paper"},
        )
        self._orders[client_order_id] = result
        return result

    async def cancel_order(self, venue_order_id: str) -> None:
        return None

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return self._orders.get(client_order_id)


def assert_fill_not_better_than_touch(side: OrderSide, price: Decimal, quote: Quote) -> None:
    """Test helper / runtime assertion."""
    if side == OrderSide.BUY and price < quote.ask:
        raise AssertionError(f"Buy filled at {price} better than ask {quote.ask}")
    if side == OrderSide.SELL and price > quote.bid:
        raise AssertionError(f"Sell filled at {price} better than bid {quote.bid}")
