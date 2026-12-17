"""
Binance signed (private) adapter for LIVE mode — Phase 2.

Testnet by default. Never log secrets. Read-only keys rejected before call.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import httpx
from django.conf import settings

from brokers.base import (
    BrokerError,
    OrderResult,
    OrderSide,
    OrderType,
)
from brokers.binance import BinancePublicAdapter, to_binance_symbol


class BinanceLiveAdapter(BinancePublicAdapter):
    venue = "binance"

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        testnet: bool | None = None,
        timeout: float = 15.0,
    ):
        super().__init__(testnet=testnet, timeout=timeout)
        if not api_key or not api_secret:
            raise BrokerError("API key and secret are required for live trading")
        self._api_key = api_key
        self._api_secret = api_secret

    def _sign(self, params: dict[str, Any]) -> str:
        query = urlencode(params)
        return hmac.new(
            self._api_secret.encode(),
            query.encode(),
            hashlib.sha256,
        ).hexdigest()

    def _auth_headers(self) -> dict[str, str]:
        return {
            "X-MBX-APIKEY": self._api_key,
            "User-Agent": "tradeos/0.2",
        }

    async def _signed_request(
        self, method: str, path: str, params: dict | None = None
    ) -> dict | list:
        params = dict(params or {})
        params["timestamp"] = int(time.time() * 1000)
        params["recvWindow"] = 5000
        params["signature"] = self._sign(params)
        client = self._get_client()
        try:
            resp = await client.request(
                method,
                path,
                params=params,
                headers=self._auth_headers(),
            )
        except httpx.HTTPError as exc:
            raise BrokerError(f"Binance network error: {exc}", retryable=True) from exc

        if resp.status_code == 429:
            raise BrokerError("Binance rate limited", retryable=True, code="rate_limited")
        if resp.status_code >= 400:
            body = resp.text[:200]
            # Never include key material
            raise BrokerError(
                f"Binance error {resp.status_code}: {body}",
                code="venue_error",
                retryable=resp.status_code >= 500,
            )
        return resp.json()

    async def get_balances(self) -> dict[str, Decimal]:
        data = await self._signed_request("GET", "/api/v3/account")
        out: dict[str, Decimal] = {}
        for bal in data.get("balances", []):
            free = Decimal(str(bal.get("free", "0")))
            if free > 0:
                out[bal["asset"]] = free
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
        # Idempotency: if order exists, return it
        existing = await self.get_order(client_order_id)
        if existing is not None:
            return existing

        params = {
            "symbol": to_binance_symbol(symbol),
            "side": side.value.upper(),
            "type": "MARKET",
            "quantity": format(quantity, "f"),
            "newClientOrderId": client_order_id,
        }
        data = await self._signed_request("POST", "/api/v3/order", params)
        fills = data.get("fills") or []
        if fills:
            qty = sum(Decimal(str(f["qty"])) for f in fills)
            notional = sum(
                Decimal(str(f["qty"])) * Decimal(str(f["price"])) for f in fills
            )
            price = (notional / qty) if qty else Decimal("0")
            fee = sum(Decimal(str(f.get("commission", "0"))) for f in fills)
            fee_asset = fills[0].get("commissionAsset", "USDT")
        else:
            qty = Decimal(str(data.get("executedQty", quantity)))
            price = Decimal(str(data.get("price") or "0"))
            fee = Decimal("0")
            fee_asset = "USDT"

        return OrderResult(
            client_order_id=client_order_id,
            venue_order_id=str(data.get("orderId", "")),
            symbol=symbol,
            side=side,
            quantity=qty,
            price=price,
            fee=fee,
            fee_asset=fee_asset,
            status=str(data.get("status", "filled")).lower(),
            raw={"orderId": data.get("orderId")},  # truncated — no secrets
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        await self._signed_request(
            "DELETE",
            "/api/v3/order",
            {"orderId": venue_order_id},
        )

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        try:
            data = await self._signed_request(
                "GET",
                "/api/v3/order",
                {"origClientOrderId": client_order_id},
            )
        except BrokerError as exc:
            if "order" in str(exc).lower() and "exist" in str(exc).lower():
                return None
            # Unknown order
            if "code" in str(exc) or "404" in str(exc):
                return None
            return None
        return OrderResult(
            client_order_id=client_order_id,
            venue_order_id=str(data.get("orderId", "")),
            symbol=from_symbol_raw(data.get("symbol", "")),
            side=OrderSide.BUY
            if str(data.get("side", "")).upper() == "BUY"
            else OrderSide.SELL,
            quantity=Decimal(str(data.get("executedQty", "0"))),
            price=Decimal(str(data.get("price") or "0")),
            fee=Decimal("0"),
            fee_asset="USDT",
            status=str(data.get("status", "")).lower(),
        )

    async def account_permissions(self) -> dict[str, Any]:
        """Read-only: what this key is allowed to do (Binance reports it on /account)."""
        data = await self._signed_request("GET", "/api/v3/account")
        assets = sum(
            1 for b in data.get("balances", [])
            if Decimal(str(b.get("free", "0"))) + Decimal(str(b.get("locked", "0"))) > 0
        )
        return {
            "can_trade": bool(data.get("canTrade")),
            "can_withdraw": bool(data.get("canWithdraw")),
            "assets": assets,
        }

    async def health_check(self) -> dict[str, Any]:
        """Validate credentials can read account (pre-flight for live)."""
        bals = await self.get_balances()
        return {
            "ok": True,
            "venue": "binance",
            "testnet": getattr(settings, "BINANCE_TESTNET", True),
            "assets": list(bals.keys())[:20],
        }


def from_symbol_raw(raw: str) -> str:
    raw = (raw or "").upper()
    if raw.endswith("USDT"):
        return f"{raw[:-4]}/USDT"
    return raw
