"""USDT/ZAR quote: Luno mid, cache, fallback."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.cache import cache

from wallet import fx


class _Resp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


@pytest.fixture(autouse=True)
def clear():
    cache.delete(fx.CACHE_KEY)
    yield
    cache.delete(fx.CACHE_KEY)


def test_mid_from_luno_and_cached(monkeypatch):
    calls = []

    def fake_get(*a, **k):
        calls.append(1)
        return _Resp({"bid": "17.90", "ask": "18.10"})

    monkeypatch.setattr(fx.httpx, "get", fake_get)
    assert fx.mid_rate() == Decimal("18.000000")
    assert fx.mid_rate() == Decimal("18.000000") and len(calls) == 1


def test_fallback_and_unavailable(monkeypatch, settings):
    def boom(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(fx.httpx, "get", boom)
    settings.WALLET_USDT_ZAR_FALLBACK = "18.5"
    assert fx.mid_rate() == Decimal("18.5")
    settings.WALLET_USDT_ZAR_FALLBACK = ""
    with pytest.raises(fx.FxUnavailable):
        fx.mid_rate()


def test_spread_direction(monkeypatch, settings):
    settings.WALLET_FX_SPREAD_PCT = "2"
    monkeypatch.setattr(fx, "mid_rate", lambda: Decimal("20"))
    assert fx.deposit_rate() == Decimal("20.400000")
    assert fx.withdrawal_rate() == Decimal("19.600000")
