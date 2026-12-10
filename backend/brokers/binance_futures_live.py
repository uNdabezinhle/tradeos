"""Binance USDⓈ-M futures — signed LIVE adapter (one-way mode, isolated margin).

What it does on each order:

* **Account setup** (once per symbol): checks the account is in one-way
  position mode, sets ISOLATED margin and the bot's leverage. A loss is then
  capped at the margin posted for that position.
* **Exits are reduce-only**: an order on the opposite side of the open position
  is sent with ``reduceOnly`` and capped at the position size, so an exit can
  never accidentally open a reverse position.
* **Exchange-side stop**: after every entry the bot's stop-loss is placed on
  Binance as a ``STOP_MARKET closePosition`` order on the mark price, so the
  position is protected between ticks (a bot on 1h candles only checks hourly).
  Flat → any leftover stop orders are cancelled.
* Quantities round down to the symbol's step size; fees come from the order's
  own trades (``userTrades``), with the taker rate as a fallback.

Testnet (testnet.binancefuture.com) unless BINANCE_TESTNET=False.
Secrets are never logged.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, Decimal
from typing import Any

from brokers.base import BrokerError, OrderResult, OrderSide, OrderType
from brokers.binance import BinanceFuturesPublicAdapter, to_binance_symbol
from brokers.binance_live import BinanceLiveAdapter, from_symbol_raw

TAKER_FEE = Decimal("0.0005")
# Binance error codes that only say "already set that way".
_ALREADY_SET = {-4046, -4059}


class BinanceFuturesLiveAdapter(BinanceLiveAdapter, BinanceFuturesPublicAdapter):
    venue = "binance_futures"
    supports_reduce_only = True

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        testnet: bool | None = None,
        leverage: Decimal | int | str = 1,
        stop_loss_pct: Decimal | str | None = None,
        timeout: float = 15.0,
    ):
        super().__init__(api_key=api_key, api_secret=api_secret, testnet=testnet,
                         timeout=timeout)
        self.leverage = max(1, int(Decimal(str(leverage or 1))))
        self.stop_loss_pct = Decimal(str(stop_loss_pct)) if stop_loss_pct else None
        self._prepared: set[str] = set()
        self._filters: dict[str, dict[str, dict]] = {}
        self._mode_checked = False

    # ------------------------------------------------------------ helpers
    async def _signed(self, method: str, path: str, params: dict | None = None,
                      ok_codes: set[int] | None = None):
        try:
            return await self._signed_request(method, path, params)
        except BrokerError as exc:
            if ok_codes and any(f'"code":{c}' in str(exc).replace(" ", "") for c in ok_codes):
                return {}
            raise

    async def _symbol_filters(self, raw: str) -> dict[str, dict]:
        if raw not in self._filters:
            info = await self._get(self.EXCHANGE_INFO_PATH)
            for s in info.get("symbols", []):
                self._filters[s["symbol"]] = {f["filterType"]: f for f in s.get("filters", [])}
        if raw not in self._filters:
            raise BrokerError(f"{raw} is not listed on Binance futures", code="unknown_symbol")
        return self._filters[raw]

    async def _prepare(self, raw: str) -> None:
        if not self._mode_checked:
            mode = await self._signed("GET", "/fapi/v1/positionSide/dual")
            if mode.get("dualSidePosition"):
                raise BrokerError(
                    "Your Binance futures account is in Hedge mode. Switch it to One-way "
                    "mode (Preferences → Position mode) so TRADΞOS can track positions.",
                    code="hedge_mode",
                )
            self._mode_checked = True
        if raw in self._prepared:
            return
        await self._signed("POST", "/fapi/v1/marginType",
                           {"symbol": raw, "marginType": "ISOLATED"}, ok_codes=_ALREADY_SET)
        await self._signed("POST", "/fapi/v1/leverage",
                           {"symbol": raw, "leverage": self.leverage})
        self._prepared.add(raw)

    async def position_amount(self, symbol: str) -> Decimal:
        """Signed open position size (negative = short) for ``symbol``."""
        raw = to_binance_symbol(symbol)
        rows = await self._signed("GET", "/fapi/v2/positionRisk", {"symbol": raw})
        return sum(
            (Decimal(str(r.get("positionAmt", "0"))) for r in rows or []
             if r.get("symbol") == raw),
            Decimal("0"),
        )

    @staticmethod
    def _round_step(qty: Decimal, step: Decimal) -> Decimal:
        if step <= 0:
            return qty
        return (qty / step).to_integral_value(rounding=ROUND_DOWN) * step

    # ------------------------------------------------------------ account
    async def get_balances(self) -> dict[str, Decimal]:
        rows = await self._signed("GET", "/fapi/v2/balance")
        return {r["asset"]: Decimal(str(r.get("balance", "0"))) for r in rows or []
                if Decimal(str(r.get("balance", "0"))) != 0}

    async def health_check(self) -> dict[str, Any]:
        bals = await self.get_balances()
        mode = await self._signed("GET", "/fapi/v1/positionSide/dual")
        return {"ok": not mode.get("dualSidePosition"), "venue": self.venue,
                "one_way_mode": not mode.get("dualSidePosition"),
                "assets": list(bals.keys())[:20]}

    # ------------------------------------------------------------ orders
    async def get_order(self, client_order_id: str) -> OrderResult | None:
        return None  # idempotency comes from the engine's client_order_id dedupe

    async def cancel_order(self, venue_order_id: str) -> None:
        raise BrokerError("Cancel by symbol only on futures", code="not_implemented")

    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
        reduce_only: bool = False,
    ) -> OrderResult:
        """``reduce_only`` (the engine sets it on exits) refuses to send anything
        when there is no matching position — e.g. the exchange stop already
        closed it — instead of opening a new one the other way."""
        if order_type != OrderType.MARKET:
            raise BrokerError("Only market orders are supported", code="not_implemented")
        raw = to_binance_symbol(symbol)
        await self._prepare(raw)
        filters = await self._symbol_filters(raw)
        lot = filters.get("MARKET_LOT_SIZE") or filters.get("LOT_SIZE") or {}
        step = Decimal(str(lot.get("stepSize", "0.001")))
        min_qty = Decimal(str(lot.get("minQty", "0")))

        held = await self.position_amount(symbol)
        reducing = (held > 0 and side == OrderSide.SELL) or (held < 0 and side == OrderSide.BUY)
        if reduce_only and not reducing:
            raise BrokerError(
                f"No open {symbol} position to close on Binance (already closed?)",
                code="position_already_closed",
            )
        qty = min(quantity, abs(held)) if reducing else quantity
        qty = self._round_step(qty, step)
        if qty <= 0 or qty < min_qty:
            raise BrokerError(
                f"Order of {qty} {symbol} is below Binance's minimum ({min_qty}). "
                "Raise the bot's allocation or position cap.",
                code="min_quantity",
            )
        if not reducing:
            min_notional = Decimal(str((filters.get("MIN_NOTIONAL") or {}).get("notional", "0")))
            quote = await self.get_quote(symbol)
            if qty * quote.mid < min_notional:
                raise BrokerError(
                    f"Order value {qty * quote.mid:.2f} USDT is below Binance's minimum "
                    f"of {min_notional} USDT for {symbol}.",
                    code="min_notional",
                )

        params = {
            "symbol": raw,
            "side": side.value.upper(),
            "type": "MARKET",
            "quantity": format(qty, "f"),
            "newClientOrderId": client_order_id[:36],
            "newOrderRespType": "RESULT",
        }
        if reducing:
            params["reduceOnly"] = "true"
        data = await self._signed("POST", "/fapi/v1/order", params)

        filled = Decimal(str(data.get("executedQty") or "0"))
        price = Decimal(str(data.get("avgPrice") or "0"))
        if filled <= 0 or price <= 0:
            raise BrokerError(f"Binance futures order not filled (status {data.get('status')})",
                              code="not_filled", retryable=True)
        fee = await self._order_fee(raw, data.get("orderId"), filled * price)

        # Exchange-side protection: re-arm the stop after an entry, clear when flat.
        remaining = held + (filled if side == OrderSide.BUY else -filled)
        await self._sync_protective_stop(raw, filters, remaining, price, reducing)

        return OrderResult(
            client_order_id=client_order_id,
            venue_order_id=str(data.get("orderId", "")),
            symbol=from_symbol_raw(raw),
            side=side,
            quantity=filled,
            price=price,
            fee=fee,
            fee_asset="USDT",
            status=str(data.get("status", "FILLED")).lower(),
            raw={"orderId": data.get("orderId"), "reduceOnly": reducing},
        )

    async def last_close_fill(self, symbol: str, local_qty: Decimal) -> OrderResult | None:
        """The most recent fill that closed a ``local_qty`` position on the
        exchange (e.g. our STOP_MARKET), aggregated over its order."""
        raw = to_binance_symbol(symbol)
        trades = await self._signed("GET", "/fapi/v1/userTrades", {"symbol": raw, "limit": 50})
        closing_side = "SELL" if local_qty > 0 else "BUY"
        trades = [t for t in trades or [] if str(t.get("side", "")).upper() == closing_side]
        if not trades:
            return None
        last_order = max(trades, key=lambda t: int(t.get("time", 0))).get("orderId")
        fills = [t for t in trades if t.get("orderId") == last_order]
        qty = sum((Decimal(str(t["qty"])) for t in fills), Decimal("0"))
        if qty <= 0:
            return None
        notional = sum((Decimal(str(t["qty"])) * Decimal(str(t["price"])) for t in fills),
                       Decimal("0"))
        fee = sum((Decimal(str(t.get("commission", "0"))) for t in fills), Decimal("0"))
        return OrderResult(
            client_order_id=f"exchange-close-{last_order}",
            venue_order_id=str(last_order),
            symbol=from_symbol_raw(raw),
            side=OrderSide.SELL if closing_side == "SELL" else OrderSide.BUY,
            quantity=min(qty, abs(local_qty)),
            price=notional / qty,
            fee=fee,
            fee_asset="USDT",
            status="filled",
            raw={"orderId": last_order, "source": "exchange"},
        )

    async def _order_fee(self, raw: str, order_id, notional: Decimal) -> Decimal:
        try:
            trades = await self._signed("GET", "/fapi/v1/userTrades",
                                        {"symbol": raw, "orderId": order_id})
            fee = sum((Decimal(str(t.get("commission", "0"))) for t in trades or []
                       if t.get("commissionAsset", "USDT") == "USDT"), Decimal("0"))
            if fee > 0:
                return fee
        except BrokerError:
            pass
        return (notional * TAKER_FEE).quantize(Decimal("0.00000001"))

    async def _sync_protective_stop(self, raw: str, filters: dict, position: Decimal,
                                    entry_price: Decimal, reducing: bool) -> None:
        if position == 0:
            await self._signed("DELETE", "/fapi/v1/allOpenOrders", {"symbol": raw})
            return
        if reducing or not self.stop_loss_pct:
            return
        tick = Decimal(str((filters.get("PRICE_FILTER") or {}).get("tickSize", "0.01")))
        sl = self.stop_loss_pct / Decimal("100")
        if position > 0:  # long: stop below, rounded up (tighter)
            stop = (entry_price * (1 - sl) / tick).to_integral_value(ROUND_CEILING) * tick
            side = "SELL"
        else:  # short: stop above, rounded down (tighter)
            stop = (entry_price * (1 + sl) / tick).to_integral_value(ROUND_FLOOR) * tick
            side = "BUY"
        await self._signed("DELETE", "/fapi/v1/allOpenOrders", {"symbol": raw})
        await self._signed("POST", "/fapi/v1/order", {
            "symbol": raw,
            "side": side,
            "type": "STOP_MARKET",
            "stopPrice": format(stop, "f"),
            "closePosition": "true",
            "workingType": "MARK_PRICE",
        })
