"""Live Binance USDⓈ-M futures adapter against a mocked exchange."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode

import httpx
import pytest

from brokers.base import BrokerError, OrderSide
from brokers.binance_futures_live import BinanceFuturesLiveAdapter

D = Decimal
INFO = {"symbols": [{"symbol": "BTCUSDT", "contractType": "PERPETUAL", "status": "TRADING",
                     "baseAsset": "BTC", "quoteAsset": "USDT", "filters": [
                         {"filterType": "PRICE_FILTER", "tickSize": "0.10"},
                         {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                         {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                         {"filterType": "MIN_NOTIONAL", "notional": "100"}]}]}


class FakeExchange:
    def __init__(self, position="0", dual=False, fill_price="90000"):
        self.position = D(position)
        self.dual = dual
        self.fill_price = fill_price
        self.calls: list[tuple[str, str, dict]] = []
        self.history: list[dict] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        params = dict(parse_qsl(req.url.query.decode()))
        self.calls.append((req.method, req.url.path, params))
        p = req.url.path
        if "signature" in params:  # every private call must be correctly signed
            sig = params.pop("signature")
            want = hmac.new(b"secret", urlencode(params).encode(), hashlib.sha256).hexdigest()
            assert sig == want and req.headers["X-MBX-APIKEY"] == "key"
        if p == "/fapi/v1/exchangeInfo":
            return httpx.Response(200, json=INFO)
        if p == "/fapi/v1/ticker/bookTicker":
            return httpx.Response(200, json={"bidPrice": "89999", "askPrice": "90001"})
        if p == "/fapi/v1/positionSide/dual":
            return httpx.Response(200, json={"dualSidePosition": self.dual})
        if p == "/fapi/v1/marginType":
            return httpx.Response(400, json={"code": -4046, "msg": "No need to change margin type."})
        if p == "/fapi/v1/leverage":
            return httpx.Response(200, json={"leverage": int(params["leverage"])})
        if p == "/fapi/v2/positionRisk":
            return httpx.Response(200, json=[{"symbol": "BTCUSDT", "positionAmt": str(self.position)}])
        if p == "/fapi/v1/order" and req.method == "POST":
            if params["type"] == "STOP_MARKET":
                return httpx.Response(200, json={"orderId": 2, "status": "NEW"})
            qty = D(params["quantity"])
            self.position += qty if params["side"] == "BUY" else -qty
            return httpx.Response(200, json={"orderId": 1, "status": "FILLED", "executedQty": str(qty),
                                             "avgPrice": self.fill_price})
        if p == "/fapi/v1/userTrades":
            if "limit" in params:  # history lookup for an exchange-side close
                return httpx.Response(200, json=self.history)
            return httpx.Response(200, json=[{"commission": "0.045", "commissionAsset": "USDT"}])
        if p == "/fapi/v1/allOpenOrders":
            return httpx.Response(200, json={"code": 200})
        if p == "/fapi/v2/balance":
            return httpx.Response(200, json=[{"asset": "USDT", "balance": "1000"}])
        return httpx.Response(404, json={"msg": p})


def adapter(ex, **kw):
    a = BinanceFuturesLiveAdapter(api_key="key", api_secret="secret", testnet=True, **kw)
    a._client = httpx.AsyncClient(base_url=a.base_url, transport=httpx.MockTransport(ex))
    return a


def run(coro):
    return asyncio.run(coro)


def orders(ex, kind="MARKET"):
    return [c[2] for c in ex.calls if c[1] == "/fapi/v1/order" and c[0] == "POST"
            and c[2]["type"] == kind]


def test_entry_sets_up_account_and_arms_exchange_stop():
    ex = FakeExchange()
    a = adapter(ex, leverage=3, stop_loss_pct="5")
    r = run(a.place_order(symbol="BTC/USDT", side=OrderSide.SELL, quantity=D("0.0119"),
                          client_order_id="tradeos-enter-short-1"))
    paths = [c[1] for c in ex.calls]
    assert "/fapi/v1/marginType" in paths  # -4046 'already isolated' tolerated
    lev = [c[2] for c in ex.calls if c[1] == "/fapi/v1/leverage"][0]
    assert lev["leverage"] == "3"
    m = orders(ex)[0]
    assert m["side"] == "SELL" and m["quantity"] == "0.011" and "reduceOnly" not in m
    stop = orders(ex, "STOP_MARKET")[0]  # short → stop above entry, on mark price
    assert stop["side"] == "BUY" and stop["closePosition"] == "true"
    assert D(stop["stopPrice"]) == D("94500.0") and stop["workingType"] == "MARK_PRICE"
    assert r.quantity == D("0.011") and r.price == D("90000") and r.fee == D("0.045")


def test_exit_is_reduce_only_capped_and_clears_stops():
    ex = FakeExchange(position="-0.011")
    a = adapter(ex, leverage=3, stop_loss_pct="5")
    run(a.place_order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=D("0.5"),
                      client_order_id="tradeos-exit-short-1"))
    m = orders(ex)[0]
    assert m["reduceOnly"] == "true" and m["quantity"] == "0.011"  # never flips
    assert ex.position == 0
    assert any(c[1] == "/fapi/v1/allOpenOrders" and c[0] == "DELETE" for c in ex.calls)
    assert orders(ex, "STOP_MARKET") == []


def test_hedge_mode_refused():
    a = adapter(FakeExchange(dual=True))
    with pytest.raises(BrokerError) as e:
        run(a.place_order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=D("0.01"),
                          client_order_id="x"))
    assert e.value.code == "hedge_mode"


def test_minimums_enforced_before_sending():
    a = adapter(FakeExchange())
    with pytest.raises(BrokerError) as e:
        run(a.place_order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=D("0.0005"),
                          client_order_id="x"))
    assert e.value.code == "min_quantity"
    b = adapter(FakeExchange())
    with pytest.raises(BrokerError) as e:  # 0.001 BTC ≈ 90 USDT < 100 notional
        run(b.place_order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=D("0.001"),
                          client_order_id="y"))
    assert e.value.code == "min_notional"


def test_position_amount_and_balances_for_reconciliation():
    a = adapter(FakeExchange(position="-0.25"))
    assert run(a.position_amount("BTC/USDT")) == D("-0.25")
    b = adapter(FakeExchange())
    assert run(b.get_balances()) == {"USDT": D("1000")}


def test_reduce_only_exit_refuses_when_exchange_already_closed():
    ex = FakeExchange(position="0")
    a = adapter(ex)
    with pytest.raises(BrokerError) as e:
        run(a.place_order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=D("0.011"),
                          client_order_id="x", reduce_only=True))
    assert e.value.code == "position_already_closed"
    assert orders(ex) == []  # nothing sent that could open a long


def test_last_close_fill_aggregates_the_stop_order():
    ex = FakeExchange()
    ex.history = [
        {"orderId": 5, "side": "SELL", "qty": "0.01", "price": "100", "commission": "0", "time": 1},
        {"orderId": 9, "side": "BUY", "qty": "0.006", "price": "94500", "commission": "0.2", "time": 5},
        {"orderId": 9, "side": "BUY", "qty": "0.005", "price": "94510", "commission": "0.2", "time": 6},
    ]
    fill = run(adapter(ex).last_close_fill("BTC/USDT", D("-0.011")))
    assert fill.side == OrderSide.BUY and fill.quantity == D("0.011")
    assert fill.fee == D("0.4") and D("94500") < fill.price < D("94510")
    assert fill.client_order_id == "exchange-close-9"
