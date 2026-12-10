"""MetaTrader 4/5 via MetaApi: data, shadow, live orders, credentials."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.crypto import decrypt_credentials
from accounts.models import VenueCredential
from brokers.base import BrokerError, OrderSide
from brokers.metatrader import (
    MetaApiAdapter,
    MetaTraderLiveAdapter,
    ShadowMetaTraderAdapter,
    to_mt_symbol,
)
from brokers.registry import build_adapter

D = Decimal
User = get_user_model()
SPEC = {"contractSize": 100000, "minVolume": 0.01, "maxVolume": 100, "volumeStep": 0.01}


def wire(adapter, handler, log=None):
    """Route the adapter's HTTP through ``handler(request) -> httpx.Response``."""
    def logged(request):
        if log is not None:
            body = json.loads(request.content) if request.content else None
            log.append((request.method, request.url.path, body))
        return handler(request)

    target = adapter._data if isinstance(adapter, ShadowMetaTraderAdapter) else adapter
    target._client = httpx.AsyncClient(transport=httpx.MockTransport(logged),
                                       headers=target._headers)
    return adapter


def run(coro):
    return asyncio.run(coro)


def make(cls=MetaApiAdapter, **kw):
    return cls(token="tok", account_id="acc-1", **kw)


def test_symbol_mapping_suffix_and_overrides():
    assert to_mt_symbol("EUR/USD") == "EURUSD"
    assert to_mt_symbol("EUR/USD", ".m") == "EURUSD.m"
    assert to_mt_symbol("NAS100/USD") == "NAS100"
    assert to_mt_symbol("WTI/USD", "c") == "USOILc"


def test_quote_and_auth_header():
    seen = {}

    def h(req):
        seen["auth"] = req.headers.get("auth-token")
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"symbol": "EURUSD", "bid": 1.0801, "ask": 1.0803,
                                         "time": "2026-12-10T12:00:00.000Z"})

    a = wire(make(region="london"), h)
    q = run(a.get_quote("EUR/USD"))
    assert q.bid == D("1.0801") and q.ask == D("1.0803")
    assert seen["auth"] == "tok"
    assert seen["url"].startswith(
        "https://mt-client-api-v1.london.agiliumtrade.ai/users/current/accounts/acc-1/symbols/EURUSD/current-price"
    )


def test_candles_come_back_ascending():
    rows = [{"time": f"2026-12-10T1{h}:00:00.000Z", "open": 1, "high": 2, "low": 0.5,
             "close": 1.5, "tickVolume": 10} for h in (2, 1, 0)]  # newest first

    def h(req):
        assert req.url.host.startswith("mt-market-data-client-api-v1.")
        assert "/timeframes/1h/candles" in req.url.path
        return httpx.Response(200, json=rows)

    candles = run(wire(make(), h).get_candles("XAU/USD", "1h", limit=3))
    assert [c.ts for c in candles] == sorted(c.ts for c in candles)
    with pytest.raises(BrokerError):
        run(make().get_candles("XAU/USD", "2h"))


@pytest.mark.parametrize("code,expected", [(401, "venue_auth"), (404, "venue_not_found"),
                                           (503, "venue_5xx")])
def test_http_errors_map_to_broker_errors(code, expected):
    a = wire(make(), lambda req: httpx.Response(code, json={"message": "x"}))
    with pytest.raises(BrokerError) as e:
        run(a.get_quote("EUR/USD"))
    assert e.value.code == expected


def test_missing_credentials_explain_where_to_add_them():
    with pytest.raises(BrokerError) as e:
        MetaApiAdapter(token="", account_id="")
    assert e.value.code == "credential_missing" and "Settings" in str(e.value)
    with pytest.raises(BrokerError):
        MetaApiAdapter(token="t", account_id="a", region="evil.host/")


def test_shadow_fills_on_paper_both_ways():
    a = wire(make(ShadowMetaTraderAdapter), lambda req: httpx.Response(
        200, json={"symbol": "EURUSD", "bid": 1.08, "ask": 1.0802}))
    sell = run(a.place_order(symbol="EUR/USD", side=OrderSide.SELL, quantity=D("1000"),
                             client_order_id="s1"))
    # filled at the bid (tiny size impact), spread-only cost
    assert D("1.08") * D("0.9999") < sell.price <= D("1.08") and sell.fee == 0


def _live_handler(positions, trade_reply=None, log=None):
    def h(req):
        p = req.url.path
        if p.endswith("/specification"):
            return httpx.Response(200, json=SPEC)
        if p.endswith("/current-price"):
            return httpx.Response(200, json={"bid": 1.08, "ask": 1.0802})
        if p.endswith("/positions"):
            return httpx.Response(200, json=positions)
        if p.endswith("/trade"):
            return httpx.Response(200, json=trade_reply or {
                "numericCode": 10009, "stringCode": "TRADE_RETCODE_DONE", "orderId": "77"})
        return httpx.Response(404)
    return h


def test_live_buy_converts_units_to_lots():
    log = []
    a = wire(make(MetaTraderLiveAdapter), _live_handler([]), log)
    r = run(a.place_order(symbol="EUR/USD", side=OrderSide.BUY, quantity=D("2345"),
                          client_order_id="b1"))
    trade = [b for m, p, b in log if p.endswith("/trade")][0]
    assert trade == {"actionType": "ORDER_TYPE_BUY", "symbol": "EURUSD", "volume": 0.02,
                     "comment": "TRADEOS"}
    assert r.quantity == D("2000") and r.price == D("1.0802") and r.venue_order_id == "77"


def test_live_exit_closes_opposite_positions_full_then_partial():
    log = []
    positions = [
        {"id": "1", "symbol": "EURUSD", "type": "POSITION_TYPE_SELL", "volume": 0.02},
        {"id": "2", "symbol": "EURUSD", "type": "POSITION_TYPE_SELL", "volume": 0.05},
        {"id": "3", "symbol": "GBPUSD", "type": "POSITION_TYPE_SELL", "volume": 1},
    ]
    a = wire(make(MetaTraderLiveAdapter), _live_handler(positions), log)
    run(a.place_order(symbol="EUR/USD", side=OrderSide.BUY, quantity=D("5000"),
                      client_order_id="c1"))  # 0.05 lots to cover
    trades = [b for m, p, b in log if p.endswith("/trade")]
    assert trades == [
        {"actionType": "POSITION_CLOSE_ID", "positionId": "1"},
        {"actionType": "POSITION_PARTIAL", "positionId": "2", "volume": 0.03},
    ]


def test_live_below_min_volume_and_rejections():
    a = wire(make(MetaTraderLiveAdapter), _live_handler([]))
    with pytest.raises(BrokerError) as e:
        run(a.place_order(symbol="EUR/USD", side=OrderSide.BUY, quantity=D("500"),
                          client_order_id="m1"))
    assert e.value.code == "min_volume"
    bad = wire(make(MetaTraderLiveAdapter), _live_handler([], {
        "numericCode": 10019, "stringCode": "TRADE_RETCODE_NO_MONEY", "message": "No money"}))
    with pytest.raises(BrokerError) as e:
        run(bad.place_order(symbol="EUR/USD", side=OrderSide.SELL, quantity=D("10000"),
                            client_order_id="m2"))
    assert e.value.code == "TRADE_RETCODE_NO_MONEY"


def test_registry_maps_credential_fields(settings):
    settings.METAAPI_TOKEN = ""
    settings.METAAPI_ACCOUNT_ID = ""
    with pytest.raises(BrokerError):
        build_adapter("metatrader", "shadow")
    a = build_adapter("metatrader", "shadow", api_key="T", api_secret="ACC",
                      extra={"region": "singapore", "symbol_suffix": ".m"})
    assert a._data.account_id == "ACC" and a._data.suffix == ".m"
    assert "singapore" in a._data.client_url
    settings.METAAPI_TOKEN, settings.METAAPI_ACCOUNT_ID = "srv", "srv-acc"
    assert build_adapter("metatrader", "shadow")._data.account_id == "srv-acc"


@pytest.fixture
def client(db):
    user = User.objects.create_user(email="mt@example.co.za", password="SecurePass1234!")
    c = APIClient()
    c.force_authenticate(user)
    c.user = user
    return c


def test_store_metatrader_credential_encrypts_extra(client):
    r = client.post("/api/v1/auth/credentials/", {
        "venue": "MetaTrader", "label": "demo", "api_key": "metaapi-token-1234",
        "api_secret": "acc-uuid", "extra": {"region": "london", "symbol_suffix": ".m"},
        "is_read_only": True}, format="json")
    assert r.status_code == 201, r.data
    assert "extra" not in r.data and "api_key" not in r.data
    cred = VenueCredential.objects.get(user=client.user)
    assert cred.venue == "metatrader"
    assert decrypt_credentials(bytes(cred.ciphertext))["extra"] == {
        "region": "london", "symbol_suffix": ".m"}


def test_bad_region_rejected(client):
    r = client.post("/api/v1/auth/credentials/", {
        "venue": "metatrader", "api_key": "t", "api_secret": "a",
        "extra": {"region": "x.evil.com/"}}, format="json")
    assert r.status_code == 400


def test_bot_data_adapter_uses_owners_metaapi_connection(client):
    from bots.venues import data_adapter

    client.post("/api/v1/auth/credentials/", {
        "venue": "metatrader", "api_key": "tok-9999", "api_secret": "acc-7",
        "extra": {"region": "london"}}, format="json")
    a = data_adapter("metatrader", client.user.id)
    assert a._data.account_id == "acc-7" and "london" in a._data.client_url


def test_old_credentials_without_extra_still_decrypt():
    from accounts.crypto import encrypt_credentials

    blob = encrypt_credentials("k", "s")
    assert decrypt_credentials(blob) == {"api_key": "k", "api_secret": "s", "extra": {}}
