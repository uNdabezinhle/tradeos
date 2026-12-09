"""Regression: engine calls each run in their own event loop (asyncio.run).

A venue adapter that pools an HTTP client must have it closed inside the loop
that created it, or the next tick fails with "Event loop is closed".
"""

import asyncio

from bots.engine import _await


class LoopBoundAdapter:
    """Mimics an httpx-backed adapter: its client is tied to one event loop."""

    def __init__(self):
        self._loop = None
        self.closed = 0

    async def get_quote(self, symbol):
        loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not loop:
            raise RuntimeError("Event loop is closed")
        self._loop = loop
        return symbol

    async def aclose(self):
        self._loop = None
        self.closed += 1


def test_await_closes_client_so_next_call_gets_fresh_loop():
    adapter = LoopBoundAdapter()
    assert _await(adapter, adapter.get_quote("BTC/USDT")) == "BTC/USDT"
    assert _await(adapter, adapter.get_quote("ETH/USDT")) == "ETH/USDT"
    assert adapter.closed == 2


def test_await_closes_client_even_when_call_fails():
    class Failing(LoopBoundAdapter):
        async def get_quote(self, symbol):
            raise ValueError("venue down")

    adapter = Failing()
    try:
        _await(adapter, adapter.get_quote("BTC/USDT"))
    except ValueError:
        pass
    assert adapter.closed == 1


def test_await_works_for_adapters_without_aclose():
    class Paper:
        async def get_quote(self, symbol):
            return 1

    p = Paper()
    assert _await(p, p.get_quote("X")) == 1


def test_shadow_binance_closes_its_data_client_each_call():
    """The real failure: ShadowBinanceAdapter wraps a pooled public client."""
    import httpx

    from brokers.binance import ShadowBinanceAdapter

    def handler(request):
        return httpx.Response(
            200,
            json={"symbol": "BTCUSDT", "bidPrice": "100", "askPrice": "102"},
        )

    adapter = ShadowBinanceAdapter(testnet=True)
    data = adapter._data
    clients = []

    def make_client():
        if data._client is None:
            data._client = httpx.AsyncClient(
                base_url=data.base_url, transport=httpx.MockTransport(handler)
            )
            clients.append(data._client)
        return data._client

    data._get_client = make_client
    _await(adapter, adapter.get_quote("BTC/USDT"))
    _await(adapter, adapter.get_quote("BTC/USDT"))
    assert len(clients) == 2  # fresh client per loop
    assert all(c.is_closed for c in clients)
    assert data._client is None
