"""Read-only API key checks for Settings → API keys → Test connection.

Builds the venue client directly (not through the live-trading gate) and only
calls account/balance endpoints. Returns:
  ok           True / False, or None if this venue can't be tested yet
  detail       one line for the user
  can_trade    True / False / None (unknown)
  can_withdraw True / False / None (unknown)
  environment  e.g. "testnet" / "mainnet"
"""

from __future__ import annotations

from django.conf import settings

from brokers.base import BrokerError


def _friendly(exc: Exception, venue: str, testnet: bool | None = None) -> str:
    text = str(exc)
    if venue == "binance" and ("-2015" in text or "-2014" in text or "401" in text):
        env = "Binance testnet" if testnet else "Binance"
        return (f"{env} rejected the key. Check it's correct and was created on "
                f"{'testnet.binance.vision' if testnet else 'binance.com'}"
                " and that this server's IP is allowed.")
    return text[:200] or "Connection failed."


async def check_key(venue: str, secrets: dict) -> dict:
    venue = (venue or "").lower()
    key, secret = secrets.get("api_key", ""), secrets.get("api_secret", "")

    if venue in ("binance", "binance_futures"):
        from brokers.binance_live import BinanceLiveAdapter

        testnet = bool(getattr(settings, "BINANCE_TESTNET", True))
        adapter = BinanceLiveAdapter(api_key=key, api_secret=secret, testnet=testnet)
        try:
            perms = await adapter.account_permissions()
        except BrokerError as exc:
            return {"ok": False, "detail": _friendly(exc, "binance", testnet),
                    "environment": "testnet" if testnet else "mainnet"}
        finally:
            await adapter.aclose()
        return {
            "ok": True,
            "detail": f"Connected. {perms['assets']} asset(s) with a balance.",
            "can_trade": perms["can_trade"],
            "can_withdraw": perms["can_withdraw"],
            "environment": "testnet" if testnet else "mainnet",
        }

    if venue == "luno":
        from brokers.luno import LunoAdapter

        adapter = LunoAdapter(api_key=key, api_secret=secret)
        try:
            bals = await adapter.get_balances()
        except BrokerError as exc:
            return {"ok": False, "detail": _friendly(exc, "luno")}
        finally:
            if hasattr(adapter, "aclose"):
                await adapter.aclose()
        return {
            "ok": True,
            "detail": f"Connected. {len(bals)} asset(s) with a balance. "
                      "Luno doesn't report key permissions; check withdrawals are off in Luno.",
            "can_trade": None,
            "can_withdraw": None,
        }

    return {"ok": None, "detail": "A connection test isn't available for this exchange yet."}
