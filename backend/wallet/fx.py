"""USDT/ZAR conversion for wallet funding.

The mid price comes from Luno's public USDTZAR ticker (cached for a minute),
or WALLET_USDT_ZAR_FALLBACK when Luno can't be reached. Deposits and
withdrawals get the mid ± WALLET_FX_SPREAD_PCT so the platform never pays
out more rand than it took in for the same USDT.
"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger("wallet")
CACHE_KEY = "wallet:fx:usdtzar"


class FxUnavailable(Exception):
    pass


def _fallback() -> Decimal | None:
    raw = getattr(settings, "WALLET_USDT_ZAR_FALLBACK", "") or ""
    try:
        val = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    return val if val > 0 else None


def mid_rate() -> Decimal:
    """ZAR per 1 USDT."""
    cached = cache.get(CACHE_KEY)
    if cached:
        return Decimal(cached)
    try:
        resp = httpx.get("https://api.luno.com/api/1/ticker", params={"pair": "USDTZAR"},
                         timeout=8.0)
        data = resp.json()
        bid, ask = Decimal(data["bid"]), Decimal(data["ask"])
        if bid <= 0 or ask <= 0:
            raise ValueError("empty book")
        mid = ((bid + ask) / 2).quantize(Decimal("0.000001"))
        cache.set(CACHE_KEY, str(mid), 60)
        return mid
    except Exception as exc:  # network, JSON, missing keys
        logger.warning("USDTZAR ticker unavailable: %s", exc)
        fb = _fallback()
        if fb is None:
            raise FxUnavailable("No USDT/ZAR price available right now.") from exc
        return fb


def spread() -> Decimal:
    return Decimal(str(getattr(settings, "WALLET_FX_SPREAD_PCT", "1")))


def deposit_rate() -> Decimal:
    """Rand charged per USDT credited (above mid)."""
    return (mid_rate() * (1 + spread() / 100)).quantize(Decimal("0.000001"))


def withdrawal_rate() -> Decimal:
    """Rand paid per USDT withdrawn (below mid)."""
    return (mid_rate() * (1 - spread() / 100)).quantize(Decimal("0.000001"))
