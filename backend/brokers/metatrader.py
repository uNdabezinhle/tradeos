"""MetaTrader 4/5 via MetaApi (https://metaapi.cloud) — one REST API for both.

Each user connects their broker's MT4/MT5 account to MetaApi, then stores the
MetaApi token and account ID in TRADΞOS (Settings → venue keys, venue
``metatrader``). The token is encrypted at rest like any venue key.

* Data: current price, symbol specification and historical candles.
* Shadow (demo): live broker prices + paper fills, long and short.
* Live: market orders and position closes on the MT account. MetaTrader sizes
  in *lots*; quantities convert via the symbol's ``contractSize`` and round
  down to ``volumeStep``. Exits close open positions on the opposite side
  (works for both netting and hedging accounts).

P&L is booked in the symbol's quote currency, so the catalogue offers
USD-quoted instruments only (the app's wallet is USD/USDT).
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from decimal import ROUND_DOWN, Decimal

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

DEFAULT_REGION = "new-york"
REGION_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
TIMEFRAMES = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
# MetaTrader trade return codes that mean the request went through.
TRADE_OK = {10008, 10009, 10010}


def to_mt_symbol(symbol: str, suffix: str = "") -> str:
    """App symbol → broker symbol (catalogue override, else BASE+QUOTE) + suffix.

    Brokers often add suffixes (EURUSD.m, XAUUSDc); the user sets theirs once
    on the credential.
    """
    from brokers.markets import find_market

    m = find_market(symbol, "metatrader")
    base, _, quote = symbol.upper().partition("/")
    if m and m.venue_symbol:
        raw = m.venue_symbol
    elif quote == "CFD":
        raw = base  # broker symbol kept as-is by the full market list (GER40/CFD -> GER40)
    else:
        raw = symbol.replace("/", "").upper()
    return f"{raw}{suffix or ''}"


def _iso_ts(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


class MetaApiAdapter(BrokerAdapter):
    """Market data for one MetaApi-connected MetaTrader account."""

    venue = "metatrader"

    def __init__(
        self,
        *,
        token: str,
        account_id: str,
        region: str = DEFAULT_REGION,
        symbol_suffix: str = "",
        timeout: float = 20.0,
    ):
        if not token or not account_id:
            raise BrokerError(
                "Connect a MetaTrader account first: add your MetaApi token and account ID "
                "under Settings → venue keys (venue 'metatrader').",
                code="credential_missing",
            )
        region = region or DEFAULT_REGION
        if not REGION_RE.match(region):
            raise BrokerError(f"Invalid MetaApi region '{region}'", code="bad_region")
        self.account_id = account_id
        self.suffix = symbol_suffix or ""
        self.client_url = f"https://mt-client-api-v1.{region}.agiliumtrade.ai"
        self.data_url = f"https://mt-market-data-client-api-v1.{region}.agiliumtrade.ai"
        self._headers = {
            "auth-token": token,
            "Accept": "application/json",
            "User-Agent": "tradeos/0.3",
        }
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None
        self._specs: dict[str, dict] = {}

    # ------------------------------------------------------------------ http
    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout, headers=self._headers)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _acct(self, path: str, data: bool = False) -> str:
        base = self.data_url if data else self.client_url
        return f"{base}/users/current/accounts/{self.account_id}{path}"

    async def _request(self, method: str, url: str, **kw):
        try:
            resp = await self._get_client().request(method, url, **kw)
        except httpx.HTTPError as exc:
            raise BrokerError(f"MetaApi network error: {exc}", retryable=True,
                              code="venue_network") from exc
        if resp.status_code == 401:
            raise BrokerError("MetaApi rejected the token (401). Check it in Settings.",
                              code="venue_auth")
        if resp.status_code == 404:
            raise BrokerError(
                "MetaApi: account not found/not deployed, or the broker doesn't list this "
                "symbol (check the symbol suffix in Settings).",
                code="venue_not_found",
            )
        if resp.status_code == 429:
            raise BrokerError("MetaApi rate limit", retryable=True, code="venue_rate_limit")
        if resp.status_code >= 500:
            raise BrokerError(f"MetaApi server error {resp.status_code}", retryable=True,
                              code="venue_5xx")
        if resp.status_code >= 400:
            raise BrokerError(f"MetaApi error {resp.status_code}: {resp.text[:200]}",
                              code="venue_4xx")
        try:
            return resp.json()
        except ValueError as exc:
            raise BrokerError("Malformed MetaApi JSON", retryable=True) from exc

    # ------------------------------------------------------------------ data
    async def get_symbols(self) -> list[SymbolSpec]:
        from brokers.markets import markets_for

        return [m.spec() for m in markets_for("metatrader")]

    async def get_spec(self, symbol: str) -> dict:
        raw = to_mt_symbol(symbol, self.suffix)
        if raw not in self._specs:
            self._specs[raw] = await self._request(
                "GET", self._acct(f"/symbols/{raw}/specification")
            )
        return self._specs[raw]

    async def get_quote(self, symbol: str) -> Quote:
        raw = to_mt_symbol(symbol, self.suffix)
        data = await self._request("GET", self._acct(f"/symbols/{raw}/current-price"))
        try:
            bid = Decimal(str(data["bid"]))
            ask = Decimal(str(data["ask"]))
        except (KeyError, TypeError, ArithmeticError) as exc:
            raise BrokerError("Malformed MetaApi price") from exc
        if bid > ask:
            raise BrokerError("Malformed quote: bid > ask")
        ts = _iso_ts(data["time"]) if data.get("time") else int(time.time())
        return Quote(symbol=symbol, bid=bid, ask=ask, ts=ts)

    async def get_candles(self, symbol: str, interval: str, limit: int = 200) -> list[Candle]:
        if interval not in TIMEFRAMES:
            raise BrokerError(f"Interval {interval} isn't available on MetaTrader",
                              code="bad_interval")
        raw = to_mt_symbol(symbol, self.suffix)
        rows = await self._request(
            "GET",
            self._acct(f"/historical-market-data/symbols/{raw}/timeframes/{interval}/candles",
                       data=True),
            params={"limit": min(int(limit), 1000)},
        )
        if not isinstance(rows, list):
            raise BrokerError("Malformed MetaApi candles")
        out = []
        for r in rows:
            try:
                out.append(Candle(
                    open=Decimal(str(r["open"])), high=Decimal(str(r["high"])),
                    low=Decimal(str(r["low"])), close=Decimal(str(r["close"])),
                    volume=Decimal(str(r.get("tickVolume") or r.get("volume") or 0)),
                    ts=_iso_ts(r["time"]),
                ))
            except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
                raise BrokerError("Malformed MetaApi candle row") from exc
        out.sort(key=lambda c: c.ts)  # MetaApi loads backwards; engine wants ascending
        return out

    async def get_balances(self) -> dict[str, Decimal]:
        info = await self._request("GET", self._acct("/account-information"))
        currency = info.get("currency", "USD")
        return {currency: Decimal(str(info.get("equity", info.get("balance", 0))))}

    async def place_order(self, **kwargs) -> OrderResult:
        raise BrokerError("Orders need the live MetaTrader adapter", code="live_disabled")

    async def cancel_order(self, venue_order_id: str) -> None:
        raise BrokerError("Not supported", code="not_implemented")

    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return None


class ShadowMetaTraderAdapter(BrokerAdapter):
    """SHADOW: live broker prices from MetaApi + paper fills (long and short)."""

    venue = "metatrader"

    def __init__(self, **kwargs):
        from brokers.paper import PaperBroker

        self._data = MetaApiAdapter(**kwargs)
        # Spread is already in the bid/ask fill; most FX/CFD brokers charge via spread.
        self._paper = PaperBroker(fee_rate=Decimal("0"))

    async def aclose(self) -> None:
        await self._data.aclose()

    async def get_symbols(self):
        return await self._data.get_symbols()

    async def get_quote(self, symbol: str) -> Quote:
        q = await self._data.get_quote(symbol)
        self._paper.set_quote(q)
        return q

    async def get_candles(self, symbol: str, interval: str, limit: int = 200):
        return await self._data.get_candles(symbol, interval, limit)

    async def get_balances(self):
        return await self._paper.get_balances()

    async def place_order(self, *, symbol, side, quantity, client_order_id,
                          order_type: OrderType = OrderType.MARKET) -> OrderResult:
        try:
            self._paper.set_quote(await self._data.get_quote(symbol))
        except BrokerError:
            pass
        return await self._paper.place_order(
            symbol=symbol, side=side, quantity=quantity,
            client_order_id=client_order_id, order_type=order_type,
        )

    async def cancel_order(self, venue_order_id: str) -> None:
        return await self._paper.cancel_order(venue_order_id)

    async def get_order(self, client_order_id: str):
        return await self._paper.get_order(client_order_id)


class MetaTraderLiveAdapter(MetaApiAdapter):
    """LIVE: real market orders on the user's MetaTrader account."""

    async def _trade(self, body: dict) -> dict:
        res = await self._request("POST", self._acct("/trade"), json=body)
        code = res.get("numericCode")
        if code not in TRADE_OK:
            raise BrokerError(
                f"MetaTrader refused the order: {res.get('stringCode')} {res.get('message', '')}",
                code=str(res.get("stringCode") or "trade_rejected"),
            )
        return res

    def _lots(self, quantity: Decimal, spec: dict) -> Decimal:
        contract = Decimal(str(spec.get("contractSize") or 1))
        step = Decimal(str(spec.get("volumeStep") or "0.01"))
        lots = (quantity / contract / step).to_integral_value(rounding=ROUND_DOWN) * step
        max_v = spec.get("maxVolume")
        if max_v is not None:
            lots = min(lots, Decimal(str(max_v)))
        return lots

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        if order_type != OrderType.MARKET:
            raise BrokerError("Only market orders are supported", code="not_implemented")
        spec = await self.get_spec(symbol)
        contract = Decimal(str(spec.get("contractSize") or 1))
        min_v = Decimal(str(spec.get("minVolume") or "0.01"))
        lots = self._lots(quantity, spec)
        if lots < min_v:
            raise BrokerError(
                f"Order is {lots} lots; the broker minimum for {symbol} is {min_v}. "
                "Raise the bot's allocation or position cap.",
                code="min_volume",
            )
        raw = to_mt_symbol(symbol, self.suffix)
        quote = await self.get_quote(symbol)
        price = quote.ask if side == OrderSide.BUY else quote.bid

        # Close opposite positions first (an exit, or the exit half of a flip).
        opposite = "POSITION_TYPE_SELL" if side == OrderSide.BUY else "POSITION_TYPE_BUY"
        positions = await self._request("GET", self._acct("/positions"))
        remaining = lots
        last = {}
        for p in positions or []:
            if remaining <= 0:
                break
            if p.get("symbol") != raw or p.get("type") != opposite:
                continue
            vol = Decimal(str(p.get("volume", 0)))
            if vol <= remaining:
                last = await self._trade({"actionType": "POSITION_CLOSE_ID",
                                          "positionId": str(p["id"])})
                remaining -= vol
            else:
                last = await self._trade({"actionType": "POSITION_PARTIAL",
                                          "positionId": str(p["id"]), "volume": float(remaining)})
                remaining = Decimal("0")
        if remaining > 0:
            last = await self._trade({
                "actionType": "ORDER_TYPE_BUY" if side == OrderSide.BUY else "ORDER_TYPE_SELL",
                "symbol": raw,
                "volume": float(remaining),
                "comment": "TRADEOS",
            })

        filled_units = lots * contract
        return OrderResult(
            client_order_id=client_order_id,
            venue_order_id=str(last.get("orderId") or last.get("positionId") or ""),
            symbol=symbol,
            side=side,
            quantity=filled_units,
            price=price,  # market fill ≈ touch; MetaApi's trade reply carries no price
            fee=Decimal("0"),
            fee_asset="USD",
            status="filled",
            raw={"lots": str(lots), "result": last},
        )
