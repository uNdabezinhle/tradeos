"""
Internal paper matching engine.

Fill model is deliberately pessimistic (FR-037):
- Buys at ask, sells at bid (never mid)
- Square-root market impact scaled to order size
- Realistic taker fees
"""

from __future__ import annotations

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

# Default taker fee by asset class (crypto)
DEFAULT_TAKER_FEE = Decimal("0.001")  # 10 bps


class PaperBroker(BrokerAdapter):
    venue = "paper"

    def __init__(
        self,
        *,
        quotes: dict[str, Quote] | None = None,
        candles: dict[str, list[Candle]] | None = None,
        fee_rate: Decimal = DEFAULT_TAKER_FEE,
        impact_coefficient: Decimal = Decimal("0.0001"),
    ):
        self._quotes = quotes or {}
        self._candles = candles or {}
        self._fee_rate = fee_rate
        self._impact = impact_coefficient
        self._orders: dict[str, OrderResult] = {}
        self._balances: dict[str, Decimal] = {"USDT": Decimal("100000")}
        self._specs = {
            "BTC/USDT": SymbolSpec(
                symbol="BTC/USDT",
                base="BTC",
                quote="USDT",
                min_quantity=Decimal("0.0001"),
                step_size=Decimal("0.0001"),
                min_notional=Decimal("10"),
            ),
            "ETH/USDT": SymbolSpec(
                symbol="ETH/USDT",
                base="ETH",
                quote="USDT",
                min_quantity=Decimal("0.001"),
                step_size=Decimal("0.001"),
                min_notional=Decimal("10"),
            ),
        }

    def set_quote(self, quote: Quote) -> None:
        self._quotes[quote.symbol] = quote

    def set_candles(self, symbol: str, candles: list[Candle]) -> None:
        self._candles[symbol] = candles

    async def get_symbols(self) -> list[SymbolSpec]:
        return list(self._specs.values())

    async def get_quote(self, symbol: str) -> Quote:
        if symbol not in self._quotes:
            # Synthetic default for local/dev
            mid = Decimal("50000") if symbol.startswith("BTC") else Decimal("3000")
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

    async def get_balances(self) -> dict[str, Decimal]:
        return dict(self._balances)

    def _fill_price(self, side: OrderSide, quote: Quote, quantity: Decimal) -> Decimal:
        """Never better than the touch. Impact increases with size."""
        # Approximate participation vs a notional unit of 1 BTC-equivalent
        notional = quantity * quote.mid
        unit = quote.mid  # 1 base unit notional
        participation = notional / unit if unit else Decimal("0")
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
