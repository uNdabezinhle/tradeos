"""
Interactive Brokers adapter scaffold (Phase 3 / E9).

IBKR typically requires TWS/Gateway and ib_insync or Client Portal API.
This module defines the contract surface without a live TWS dependency.
"""

from __future__ import annotations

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


class IBKRAdapter(BrokerAdapter):
    venue = "ibkr"

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 7497,
        client_id: int = 1,
        paper: bool = True,
    ):
        self.host = host
        self.port = port
        self.client_id = client_id
        self.paper = paper

    async def get_symbols(self) -> list[SymbolSpec]:
        return [
            SymbolSpec(
                symbol="AAPL/USD",
                base="AAPL",
                quote="USD",
                min_quantity=Decimal("1"),
                step_size=Decimal("1"),
                min_notional=Decimal("1"),
            )
        ]

    async def get_quote(self, symbol: str) -> Quote:
        # Synthetic until TWS connected
        mid = Decimal("180")
        return Quote(
            symbol=symbol,
            bid=mid - Decimal("0.05"),
            ask=mid + Decimal("0.05"),
            ts=int(time.time()),
        )

    async def get_candles(
        self, symbol: str, interval: str, limit: int = 200
    ) -> list[Candle]:
        q = await self.get_quote(symbol)
        mid = q.mid
        now = int(time.time())
        return [
            Candle(mid, mid, mid, mid, Decimal("1"), now - (limit - i) * 3600)
            for i in range(limit)
        ]

    async def get_balances(self) -> dict[str, Decimal]:
        raise BrokerError(
            "IBKR balances require TWS/Gateway connection (not configured).",
            code="not_configured",
        )

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        raise BrokerError(
            "IBKR order routing requires TWS/Gateway and LEGAL_LIVE_APPROVED. "
            "Install ib_insync or Client Portal bridge to enable.",
            code="not_implemented",
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        raise BrokerError("IBKR not connected", code="not_configured")

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return None
