"""Luno adapter — public ticker + signed private endpoints when keys provided."""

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


def to_luno_pair(symbol: str) -> str:
    base, _, quote = symbol.partition("/")
    base = "XBT" if base.upper() == "BTC" else base.upper()
    return f"{base}{quote.upper()}"


class LunoAdapter(BrokerAdapter):
    venue = "luno"

    def __init__(
        self,
        *,
        api_key: str = "",
        api_secret: str = "",
        timeout: float = 15.0,
    ):
        self._api_key = api_key
        self._api_secret = api_secret
        self._timeout = timeout
        self._base = "https://api.luno.com"

    def _sign(self, path: str, params: dict) -> dict[str, str]:
        """Luno uses HTTP Basic auth with key id + secret (not HMAC query)."""
        # Official Luno API auth: Authorization Basic base64(key_id:key_secret)
        import base64

        token = base64.b64encode(
            f"{self._api_key}:{self._api_secret}".encode()
        ).decode()
        return {"Authorization": f"Basic {token}", "User-Agent": "tradeos/0.2"}

    async def get_symbols(self) -> list[SymbolSpec]:
        return [
            SymbolSpec(
                symbol="BTC/ZAR",
                base="BTC",
                quote="ZAR",
                min_quantity=Decimal("0.0001"),
                step_size=Decimal("0.0001"),
                min_notional=Decimal("10"),
            ),
            SymbolSpec(
                symbol="ETH/ZAR",
                base="ETH",
                quote="ZAR",
                min_quantity=Decimal("0.001"),
                step_size=Decimal("0.001"),
                min_notional=Decimal("10"),
            ),
        ]

    async def get_quote(self, symbol: str) -> Quote:
        pair = to_luno_pair(symbol)
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.get(
                    f"{self._base}/api/1/ticker", params={"pair": pair}
                )
            if resp.status_code >= 400:
                raise BrokerError(
                    f"Luno ticker error {resp.status_code}: {resp.text[:200]}",
                    retryable=resp.status_code >= 500,
                )
            data = resp.json()
            bid = Decimal(str(data["bid"]))
            ask = Decimal(str(data["ask"]))
            if bid > ask:
                raise BrokerError("Malformed Luno quote: bid > ask")
            return Quote(symbol=symbol, bid=bid, ask=ask, ts=int(time.time()))
        except BrokerError:
            raise
        except Exception as exc:
            raise BrokerError(f"Luno network error: {exc}", retryable=True) from exc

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
        if not self._api_key or not self._api_secret:
            raise BrokerError("Luno credentials required", code="credential_missing")
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(
                f"{self._base}/api/1/balance",
                headers=self._sign("/api/1/balance", {}),
            )
        if resp.status_code >= 400:
            raise BrokerError(
                f"Luno balance error {resp.status_code}: {resp.text[:200]}",
                code="venue_error",
                retryable=resp.status_code >= 500,
            )
        data = resp.json()
        out: dict[str, Decimal] = {}
        for bal in data.get("balance", []):
            asset = bal.get("asset", "")
            # Map XBT → BTC for engine consistency
            if asset == "XBT":
                asset = "BTC"
            free = Decimal(str(bal.get("balance", "0"))) - Decimal(
                str(bal.get("reserved", "0"))
            )
            if free > 0:
                out[asset] = free
        return out

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        if not self._api_key or not self._api_secret:
            raise BrokerError("Luno credentials required", code="credential_missing")
        pair = to_luno_pair(symbol)
        # Market-ish: post-only false market via type MARKET if supported; else volume order
        path = "/api/1/marketorder"
        params = {
            "pair": pair,
            "type": "BUY" if side == OrderSide.BUY else "SELL",
        }
        if side == OrderSide.BUY:
            # counter volume approx — use quote notional estimate from ticker
            q = await self.get_quote(symbol)
            params["counter_volume"] = format(quantity * q.ask, "f")
        else:
            params["base_volume"] = format(quantity, "f")
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{self._base}{path}",
                data=params,
                headers=self._sign(path, params),
            )
        if resp.status_code >= 400:
            raise BrokerError(
                f"Luno order error {resp.status_code}: {resp.text[:200]}",
                code="venue_error",
                retryable=resp.status_code >= 500,
            )
        data = resp.json()
        return OrderResult(
            client_order_id=client_order_id,
            venue_order_id=str(data.get("order_id", "")),
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=Decimal("0"),
            fee=Decimal("0"),
            fee_asset="ZAR",
            status="submitted",
            raw={"order_id": data.get("order_id")},
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        if not self._api_key:
            return
        path = "/api/1/stoporder"
        params = {"order_id": venue_order_id}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            await client.post(
                f"{self._base}{path}",
                data=params,
                headers=self._sign(path, params),
            )

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return None
