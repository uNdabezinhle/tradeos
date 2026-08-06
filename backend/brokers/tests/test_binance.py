"""Binance symbol helpers + public adapter structure (no live network in CI)."""

from __future__ import annotations

from brokers.binance import from_binance_symbol, to_binance_symbol


def test_symbol_round_trip():
    assert to_binance_symbol("BTC/USDT") == "BTCUSDT"
    assert from_binance_symbol("BTCUSDT") == "BTC/USDT"
    assert to_binance_symbol("ETH/USDT") == "ETHUSDT"
