"""Fetch every tradable market from each venue and store it (brokers.VenueMarket).

Public lists (shared, owner=None), refreshed by a daily Celery task:
  paper           Binance mainnet spot, USDT pairs (paper bots use real Binance prices)
  binance         Binance spot (testnet or mainnet, same as the bots use)
  binance_futures Binance USDT-M perpetuals (testnet or mainnet)
  luno            Luno exchange markets

Per-user lists (need the user's own key), refreshed on request:
  metatrader      the broker's symbols through MetaApi
  alpaca          Alpaca's active, tradable assets

MetaTrader symbols are stored so they round-trip to the broker:
  EURUSD / XAUUSD  -> EUR/USD, XAU/USD (six letters: two 3-letter codes)
  GER40, NGAS ...  -> GER40/CFD, NGAS/CFD (to_mt_symbol sends the base as-is)
The user's symbol suffix (e.g. ".m") is stripped first; symbols carrying a
different suffix are skipped and counted.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from brokers.models import MarketSync, VenueMarket

PUBLIC_VENUES = ("paper", "binance", "binance_futures", "luno")
USER_VENUES = ("metatrader", "alpaca")
TIMEOUT = 30.0

_CURRENCIES = {
    "USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "ZAR", "SEK", "NOK", "DKK",
    "SGD", "HKD", "MXN", "TRY", "PLN", "CZK", "HUF", "CNH", "ILS", "THB", "RUB", "INR",
    "KRW", "BRL",
}
_MAJORS = {"EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "AUD/USD", "NZD/USD", "USD/CAD"}
_METALS = {"XAU": "Gold", "XAG": "Silver", "XPT": "Platinum", "XPD": "Palladium"}
_ENERGY = ("OIL", "WTI", "BRENT", "NGAS", "NATGAS", "GAS", "XTI", "XBR", "XNG")
_INDEX = ("US30", "US500", "SPX", "NAS", "USTEC", "US100", "GER", "DE30", "DE40", "UK100",
          "FTSE", "JP225", "NIK", "FRA40", "EU50", "STOXX", "AUS200", "HK50", "SA40",
          "ESP35", "IT40", "CHINA", "DJ30", "US2000", "VIX")
_CRYPTO = ("BTC", "ETH", "LTC", "XRP", "SOL", "ADA", "DOGE", "BCH", "DOT", "BNB", "LINK")


class SyncError(Exception):
    pass


# ------------------------------------------------------------------ fetchers
def _binance_rows(data: dict, *, usdt_only: bool, futures: bool) -> list[dict]:
    rows = []
    for s in data.get("symbols", []):
        if s.get("status") != "TRADING":
            continue
        if futures and s.get("contractType") != "PERPETUAL":
            continue
        base, quote = s.get("baseAsset", ""), s.get("quoteAsset", "")
        if not base or not quote or (usdt_only and quote != "USDT"):
            continue
        rows.append({
            "symbol": f"{base}/{quote}", "base": base, "quote": quote, "name": "",
            "category": "Perpetuals" if futures else f"{quote} pairs",
            "venue_symbol": s.get("symbol", ""),
        })
    return rows


def fetch_binance(*, futures: bool, testnet: bool, usdt_only: bool = False) -> list[dict]:
    if futures:
        host = "https://testnet.binancefuture.com" if testnet else "https://fapi.binance.com"
        url = f"{host}/fapi/v1/exchangeInfo"
    else:
        host = "https://testnet.binance.vision" if testnet else "https://api.binance.com"
        url = f"{host}/api/v3/exchangeInfo"
    resp = httpx.get(url, timeout=TIMEOUT)
    resp.raise_for_status()
    return _binance_rows(resp.json(), usdt_only=usdt_only, futures=futures)


def fetch_luno() -> list[dict]:
    resp = httpx.get("https://api.luno.com/api/exchange/1/markets", timeout=TIMEOUT)
    resp.raise_for_status()
    rows = []
    for m in resp.json().get("markets", []):
        if str(m.get("trading_status", "ACTIVE")).upper() not in ("ACTIVE", "POST_ONLY"):
            continue
        base = str(m.get("base_currency", "")).upper()
        quote = str(m.get("counter_currency", "")).upper()
        if not base or not quote:
            continue
        base = "BTC" if base == "XBT" else base
        rows.append({
            "symbol": f"{base}/{quote}", "base": base, "quote": quote, "name": "",
            "category": f"{quote} pairs", "venue_symbol": str(m.get("market_id", "")),
        })
    return rows


def mt_row(raw: str, suffix: str = "", description: str = "") -> dict | None:
    """One MetaTrader symbol -> app row, or None if it can't round-trip."""
    sym = raw.strip()
    if suffix and sym.endswith(suffix):
        sym = sym[: -len(suffix)]
    sym = sym.upper()
    if not re.fullmatch(r"[A-Z0-9]{2,20}", sym):
        return None  # carries a different suffix/prefix than the user's setting
    if re.fullmatch(r"[A-Z]{6}", sym) and (sym[:3] in _CURRENCIES or sym[:3] in _METALS) \
            and sym[3:] in _CURRENCIES:
        base, quote = sym[:3], sym[3:]
        symbol = f"{base}/{quote}"
        if base in _METALS:
            category, name = "Metals", f"{_METALS[base]} / {quote}"
        else:
            category = "Forex majors" if symbol in _MAJORS else (
                "Forex (ZAR)" if "ZAR" in (base, quote) else "Forex crosses & exotics")
            name = description
        return {"symbol": symbol, "base": base, "quote": quote, "name": name,
                "category": category, "venue_symbol": sym}
    if sym.startswith(_ENERGY):
        category = "Energy"
    elif sym.startswith(_INDEX):
        category = "Indices"
    elif sym.startswith(_CRYPTO):
        category = "Crypto CFDs"
    elif sym[:3] in _METALS:
        category = "Metals"
    else:
        category = "Other CFDs"
    return {"symbol": f"{sym}/CFD", "base": sym, "quote": "CFD", "name": description,
            "category": category, "venue_symbol": sym}


async def fetch_metatrader(secrets: dict) -> tuple[list[dict], int]:
    from brokers.metatrader import MetaApiAdapter
    from brokers.registry import _metatrader_kwargs

    kw = _metatrader_kwargs({"api_key": secrets.get("api_key"),
                             "api_secret": secrets.get("api_secret"),
                             "extra": secrets.get("extra")})
    adapter = MetaApiAdapter(**kw)
    try:
        raw = await adapter._request("GET", adapter._acct("/symbols"))
    finally:
        await adapter.aclose()
    names = raw if isinstance(raw, list) else []
    rows, skipped = [], 0
    for name in names:
        row = mt_row(str(name), kw.get("symbol_suffix", ""))
        if row is None:
            skipped += 1
        else:
            rows.append(row)
    return rows, skipped


async def fetch_alpaca(secrets: dict) -> list[dict]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.get(
            "https://paper-api.alpaca.markets/v2/assets",
            params={"status": "active"},
            headers={"APCA-API-KEY-ID": secrets.get("api_key", ""),
                     "APCA-API-SECRET-KEY": secrets.get("api_secret", "")},
        )
    if resp.status_code in (401, 403):
        raise SyncError("Alpaca rejected the key.")
    resp.raise_for_status()
    rows = []
    for a in resp.json():
        if not a.get("tradable"):
            continue
        sym = str(a.get("symbol", "")).upper()
        name = str(a.get("name") or "")[:128]
        if a.get("class") == "crypto":
            base, _, quote = sym.partition("/")
            if not quote:
                continue
            rows.append({"symbol": f"{base}/{quote}", "base": base, "quote": quote,
                         "name": name, "category": "Crypto", "venue_symbol": sym})
            continue
        if not re.fullmatch(r"[A-Z0-9.]{1,12}", sym):
            continue
        category = "ETFs" if " ETF" in name.upper() or name.upper().endswith("ETF") else (
            f"US stocks ({a.get('exchange')})" if a.get("exchange") else "US stocks")
        rows.append({"symbol": f"{sym}/USD", "base": sym, "quote": "USD", "name": name,
                     "category": category, "venue_symbol": sym})
    return rows


# ------------------------------------------------------------------ storing
def _store(venue: str, owner, rows: list[dict], detail: str = "") -> int:
    seen, clean = set(), []
    for r in rows:
        if r["symbol"] in seen:
            continue
        seen.add(r["symbol"])
        clean.append(VenueMarket(
            venue=venue, owner=owner, symbol=r["symbol"][:40], base=r["base"][:24],
            quote=r["quote"][:12], name=(r.get("name") or "")[:128],
            category=(r.get("category") or "")[:48],
            venue_symbol=(r.get("venue_symbol") or "")[:40],
        ))
    with transaction.atomic():
        VenueMarket.objects.filter(venue=venue, owner=owner).delete()
        VenueMarket.objects.bulk_create(clean, batch_size=1000)
        MarketSync.objects.update_or_create(
            venue=venue, owner=owner,
            defaults={"synced_at": timezone.now(), "count": len(clean), "ok": True,
                      "detail": detail[:255]},
        )
    return len(clean)


def _record_failure(venue: str, owner, detail: str) -> None:
    MarketSync.objects.update_or_create(
        venue=venue, owner=owner, defaults={"ok": False, "detail": detail[:255]})


def sync_public(venue: str) -> int:
    testnet = bool(getattr(settings, "BINANCE_TESTNET", True))
    try:
        if venue == "paper":
            rows = fetch_binance(futures=False, testnet=False, usdt_only=True)
        elif venue == "binance":
            rows = fetch_binance(futures=False, testnet=testnet)
        elif venue == "binance_futures":
            rows = fetch_binance(futures=True, testnet=testnet)
        elif venue == "luno":
            rows = fetch_luno()
        else:
            raise SyncError(f"{venue} has no public market list.")
    except (httpx.HTTPError, ValueError, SyncError) as exc:
        _record_failure(venue, None, str(exc))
        raise SyncError(f"Couldn't load {venue} markets: {exc}") from exc
    if not rows:
        _record_failure(venue, None, "The venue returned no markets.")
        raise SyncError(f"{venue} returned no markets.")
    return _store(venue, None, rows)


def sync_all_public() -> dict[str, Any]:
    out = {}
    for v in PUBLIC_VENUES:
        try:
            out[v] = sync_public(v)
        except SyncError as exc:
            out[v] = str(exc)
    return out


def sync_for_user(user, venue: str) -> dict[str, Any]:
    """Refresh a user's own MetaTrader / Alpaca list with their stored key."""
    from accounts.crypto import decrypt_credentials
    from accounts.models import VenueCredential

    cred = (VenueCredential.objects.filter(user=user, venue=venue)
            .order_by("-created_at").first())
    if cred is None:
        raise SyncError("Add an API key for this venue in Settings → Exchange API keys first.")
    secrets = decrypt_credentials(bytes(cred.ciphertext))
    skipped = 0
    try:
        if venue == "metatrader":
            rows, skipped = asyncio.run(asyncio.wait_for(fetch_metatrader(secrets), 40))
        elif venue == "alpaca":
            rows = asyncio.run(asyncio.wait_for(fetch_alpaca(secrets), 40))
        else:
            raise SyncError(f"{venue} lists are shared; nothing to refresh per user.")
    except TimeoutError as exc:
        _record_failure(venue, user, "The venue didn't answer in time.")
        raise SyncError("The venue didn't answer in time.") from exc
    except SyncError as exc:
        _record_failure(venue, user, str(exc))
        raise
    except Exception as exc:  # BrokerError, httpx errors
        _record_failure(venue, user, str(exc))
        raise SyncError(str(exc)[:200]) from exc
    detail = (f"{skipped} symbol(s) skipped: they use a different suffix than your "
              f"key's setting.") if skipped else ""
    count = _store(venue, user, rows, detail)
    return {"count": count, "skipped": skipped, "detail": detail}
