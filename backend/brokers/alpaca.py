"""
Alpaca paper/live adapter scaffold (E9).

Public market data + paper trading endpoints. Full live wiring mirrors Binance.
"""

from __future__ import annotations

import time
from decimal import Decimal

import httpx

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


class AlpacaAdapter(BrokerAdapter):
    venue = "alpaca"

    def __init__(
        self,
        *,
        api_key: str = "",
        api_secret: str = "",
        paper: bool = True,
        timeout: float = 15.0,
    ):
        self._api_key = api_key
        self._api_secret = api_secret
        self._paper = paper
        base = (
            "https://paper-api.alpaca.markets"
            if paper
            else "https://api.alpaca.markets"
        )
        self._trade_base = base
        self._data_base = "https://data.alpaca.markets"
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _headers(self) -> dict[str, str]:
        h = {"User-Agent": "tradeos/0.2"}
        if self._api_key:
            h["APCA-API-KEY-ID"] = self._api_key
            h["APCA-API-SECRET-KEY"] = self._api_secret
        return h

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
        # Without keys, return synthetic for scaffold tests
        if not self._api_key:
            mid = Decimal("180")
            return Quote(
                symbol=symbol,
                bid=mid - Decimal("0.05"),
                ask=mid + Decimal("0.05"),
                ts=int(time.time()),
            )
        raise BrokerError(
            "Alpaca live quote requires configured API keys",
            code="not_configured",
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
        if not self._api_key:
            raise BrokerError("Alpaca credentials required", code="credential_missing")
        async with httpx.AsyncClient(
            base_url=self._trade_base, timeout=self._timeout, headers=self._headers()
        ) as client:
            resp = await client.get("/v2/account")
            if resp.status_code >= 400:
                raise BrokerError(
                    f"Alpaca account error {resp.status_code}: {resp.text[:200]}",
                    code="venue_error",
                )
            data = resp.json()
            return {"USD": Decimal(str(data.get("cash", "0")))}

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        if not self._api_key:
            raise BrokerError(
                "Alpaca credentials required for orders", code="credential_missing"
            )
        # Normalise BTC/USD → BTCUSD style equity symbol for stocks (AAPL/USD → AAPL)
        alpaca_symbol = symbol.split("/")[0]
        body = {
            "symbol": alpaca_symbol,
            "qty": str(quantity),
            "side": side.value,
            "type": "market",
            "time_in_force": "day",
            "client_order_id": client_order_id,
        }
        async with httpx.AsyncClient(
            base_url=self._trade_base, timeout=self._timeout, headers=self._headers()
        ) as client:
            resp = await client.post("/v2/orders", json=body)
            if resp.status_code >= 400:
                raise BrokerError(
                    f"Alpaca order error {resp.status_code}: {resp.text[:200]}",
                    code="venue_error",
                    retryable=resp.status_code >= 500,
                )
            data = resp.json()
        return OrderResult(
            client_order_id=client_order_id,
            venue_order_id=str(data.get("id", "")),
            symbol=symbol,
            side=side,
            quantity=Decimal(str(data.get("qty") or quantity)),
            price=Decimal(str(data.get("filled_avg_price") or "0")),
            fee=Decimal("0"),
            fee_asset="USD",
            status=str(data.get("status", "accepted")),
            raw={"id": data.get("id")},
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        return None

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return None
