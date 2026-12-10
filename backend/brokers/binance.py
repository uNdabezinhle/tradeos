"""
Binance public market data adapter.

Phase 1: public candles/quotes only (no signed trading).
Testnet base URL used when BINANCE_TESTNET=True (default).
"""

from __future__ import annotations

import time
from decimal import Decimal

import httpx
from django.conf import settings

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

INTERVAL_MAP = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
    "4h": "4h",
    "1d": "1d",
}


def to_binance_symbol(symbol: str) -> str:
    """BTC/USDT → BTCUSDT"""
    return symbol.replace("/", "").upper()


def from_binance_symbol(raw: str, quote: str = "USDT") -> str:
    raw = raw.upper()
    if raw.endswith(quote):
        return f"{raw[: -len(quote)]}/{quote}"
    return raw


class BinancePublicAdapter(BrokerAdapter):
    venue = "binance"
    TESTNET_URL = "https://testnet.binance.vision"
    MAINNET_URL = "https://api.binance.com"
    EXCHANGE_INFO_PATH = "/api/v3/exchangeInfo"
    BOOK_TICKER_PATH = "/api/v3/ticker/bookTicker"
    KLINES_PATH = "/api/v3/klines"

    def __init__(self, *, testnet: bool | None = None, timeout: float = 15.0):
        if testnet is None:
            testnet = getattr(settings, "BINANCE_TESTNET", True)
        self.base_url = self.TESTNET_URL if testnet else self.MAINNET_URL
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self._timeout,
                headers={"User-Agent": "tradeos/0.1"},
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _get(self, path: str, params: dict | None = None) -> list | dict:
        client = self._get_client()
        try:
            resp = await client.get(path, params=params or {})
        except httpx.HTTPError as exc:
            raise BrokerError(f"Binance network error: {exc}", retryable=True) from exc
        if resp.status_code == 429:
            raise BrokerError(
                "Binance rate limited",
                retryable=True,
                retry_after=float(resp.headers.get("Retry-After", "5")),
                code="rate_limited",
            )
        if resp.status_code >= 500:
            raise BrokerError(
                f"Binance server error {resp.status_code}",
                retryable=True,
                code="venue_5xx",
            )
        if resp.status_code >= 400:
            # Truncate body — never log secrets (none on public endpoints)
            body = resp.text[:200]
            raise BrokerError(f"Binance error {resp.status_code}: {body}", code="venue_4xx")
        try:
            return resp.json()
        except Exception as exc:
            raise BrokerError("Malformed Binance JSON", retryable=True) from exc

    async def get_symbols(self) -> list[SymbolSpec]:
        data = await self._get(self.EXCHANGE_INFO_PATH)
        out: list[SymbolSpec] = []
        for s in data.get("symbols", []):
            if s.get("status") != "TRADING":
                continue
            if s.get("quoteAsset") != "USDT":
                continue
            if not self._include_symbol(s):
                continue
            symbol = f"{s['baseAsset']}/{s['quoteAsset']}"
            min_qty = Decimal("0.0001")
            step = Decimal("0.0001")
            min_notional = Decimal("10")
            for f in s.get("filters", []):
                if f.get("filterType") == "LOT_SIZE":
                    min_qty = Decimal(f["minQty"])
                    step = Decimal(f["stepSize"])
                if f.get("filterType") in ("MIN_NOTIONAL", "NOTIONAL"):
                    min_notional = Decimal(f.get("minNotional") or f.get("notional") or "10")
            out.append(
                SymbolSpec(
                    symbol=symbol,
                    base=s["baseAsset"],
                    quote=s["quoteAsset"],
                    min_quantity=min_qty,
                    step_size=step,
                    min_notional=min_notional,
                )
            )
        return out

    async def get_quote(self, symbol: str) -> Quote:
        raw = to_binance_symbol(symbol)
        data = await self._get(self.BOOK_TICKER_PATH, {"symbol": raw})
        try:
            bid = Decimal(str(data["bidPrice"]))
            ask = Decimal(str(data["askPrice"]))
        except (KeyError, Exception) as exc:
            raise BrokerError("Malformed quote from Binance") from exc
        if bid > ask:
            raise BrokerError("Malformed quote: bid > ask")
        return Quote(symbol=symbol, bid=bid, ask=ask, ts=int(time.time()))

    async def get_candles(
        self, symbol: str, interval: str, limit: int = 200
    ) -> list[Candle]:
        raw = to_binance_symbol(symbol)
        bi = INTERVAL_MAP.get(interval, interval)
        data = await self._get(
            self.KLINES_PATH,
            {"symbol": raw, "interval": bi, "limit": min(limit, 1000)},
        )
        candles: list[Candle] = []
        if not isinstance(data, list):
            raise BrokerError("Malformed klines from Binance")
        for row in data:
            try:
                candles.append(
                    Candle(
                        open=Decimal(str(row[1])),
                        high=Decimal(str(row[2])),
                        low=Decimal(str(row[3])),
                        close=Decimal(str(row[4])),
                        volume=Decimal(str(row[5])),
                        ts=int(row[0]) // 1000,
                    )
                )
            except Exception as exc:
                raise BrokerError("Malformed candle row from Binance") from exc
        return candles

    def _include_symbol(self, info: dict) -> bool:
        return True

    async def get_balances(self) -> dict[str, Decimal]:
        raise BrokerError(
            "Private balances require signed API (Phase 2 live trading).",
            code="not_implemented",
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
            "Live order placement is disabled on the public adapter. "
            "Use paper/shadow mode or Phase 2 live trading.",
            code="live_disabled",
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        raise BrokerError("Not available on public adapter", code="not_implemented")

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return None


class ShadowBinanceAdapter(BrokerAdapter):
    """
    SHADOW mode: live Binance public data + paper fills (ADR-002).
    """

    venue = "binance"

    def __init__(self, **kwargs):
        from brokers.paper import PaperBroker

        self._data = BinancePublicAdapter(**kwargs)
        self._paper = PaperBroker()

    async def aclose(self) -> None:
        """Close the pooled public-data HTTP client (see bots.engine._await)."""
        await self._data.aclose()

    async def get_symbols(self) -> list[SymbolSpec]:
        return await self._data.get_symbols()

    async def get_quote(self, symbol: str) -> Quote:
        q = await self._data.get_quote(symbol)
        self._paper.set_quote(q)
        return q

    async def get_candles(
        self, symbol: str, interval: str, limit: int = 200
    ) -> list[Candle]:
        return await self._data.get_candles(symbol, interval, limit)

    async def get_balances(self) -> dict[str, Decimal]:
        return await self._paper.get_balances()

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        # Ensure paper has latest quote
        try:
            q = await self._data.get_quote(symbol)
            self._paper.set_quote(q)
        except BrokerError:
            pass
        return await self._paper.place_order(
            symbol=symbol,
            side=side,
            quantity=quantity,
            client_order_id=client_order_id,
            order_type=order_type,
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        return await self._paper.cancel_order(venue_order_id)

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return await self._paper.get_order(client_order_id)


class BinanceFuturesPublicAdapter(BinancePublicAdapter):
    """USDⓈ-M perpetual futures public data (fapi): prices, candles, funding."""

    venue = "binance_futures"
    TESTNET_URL = "https://testnet.binancefuture.com"
    MAINNET_URL = "https://fapi.binance.com"
    EXCHANGE_INFO_PATH = "/fapi/v1/exchangeInfo"
    BOOK_TICKER_PATH = "/fapi/v1/ticker/bookTicker"
    KLINES_PATH = "/fapi/v1/klines"

    def _include_symbol(self, info: dict) -> bool:
        return info.get("contractType") == "PERPETUAL"

    async def get_funding_rate(self, symbol: str) -> Decimal:
        """Current funding rate per 8h period (e.g. 0.0001 = 0.01%)."""
        data = await self._get("/fapi/v1/premiumIndex", {"symbol": to_binance_symbol(symbol)})
        try:
            return Decimal(str(data["lastFundingRate"]))
        except (KeyError, TypeError, Exception) as exc:
            raise BrokerError("Malformed funding rate from Binance futures") from exc


class ShadowBinanceFuturesAdapter(ShadowBinanceAdapter):
    """SHADOW futures: live perpetual prices + paper fills, longs and shorts."""

    venue = "binance_futures"

    def __init__(self, **kwargs):
        from brokers.paper import PaperBroker

        self._data = BinanceFuturesPublicAdapter(**kwargs)
        self._paper = PaperBroker(fee_rate=Decimal("0.0005"))  # futures taker fee

    async def get_funding_rate(self, symbol: str) -> Decimal:
        return await self._data.get_funding_rate(symbol)
