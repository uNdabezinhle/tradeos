"""Rand conversion for tax figures."""

from __future__ import annotations

from decimal import Decimal

USD_LIKE = {"USDT", "USDC", "USD", "BUSD", "FDUSD"}


def quote_of(symbol: str) -> str:
    return symbol.split("/")[1].upper() if "/" in symbol else "USD"


def base_of(symbol: str) -> str:
    return symbol.split("/")[0].upper() if "/" in symbol else symbol.upper()


def zar_per_quote(symbol: str) -> Decimal | None:
    """ZAR per 1 unit of the quote currency, now. USD stablecoins use the
    USDT/ZAR rate (treated as 1 USD); other quotes are unknown (None)."""
    q = quote_of(symbol)
    if q == "ZAR":
        return Decimal("1")
    if q in USD_LIKE:
        from django.conf import settings

        from wallet.fx import mid_rate

        if getattr(settings, "TESTING", False) and not getattr(settings, "TAX_FX_LIVE", False):
            return None  # no network from the test suite
        return mid_rate()
    return None
