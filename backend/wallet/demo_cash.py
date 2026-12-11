"""Demo cash: a bookkeeping credit so people can try bots without real money.

On by default in DEBUG. On a deployed server it needs DEMO_CASH_ENABLED=True,
and it switches itself off whenever anything on the server can touch real
money (live wallet funding, live pools, live trading) — the same ledger feeds
withdrawals, pools and live order sizing, so demo cash must never mix with
real cash.

Outside DEBUG each top-up is capped (DEMO_CASH_MAX_SEED) and a user's free
cash can't be topped up past DEMO_CASH_MAX_BALANCE.

Seeded cash is also never withdrawable: if live funding is switched on later,
`seeded_total` is subtracted from what a user can withdraw.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db.models import Sum

from wallet.models import LedgerEntry, LedgerTransaction


def _dec(name: str, default: str) -> Decimal:
    try:
        return Decimal(str(getattr(settings, name, default) or default))
    except (InvalidOperation, TypeError):
        return Decimal(default)


def blocked_reason() -> str | None:
    """None when demo cash may be seeded on this server, else why not."""
    if not (settings.DEBUG or getattr(settings, "DEMO_CASH_ENABLED", False)):
        return "Demo cash is switched off on this server."
    from wallet import funding

    if funding.mode() == "live":
        return "Demo cash is off while real-money wallet funding is on."
    if getattr(settings, "POOLS_LIVE_ENABLED", False):
        return "Demo cash is off while real-money pools are on."
    if getattr(settings, "LIVE_TRADING_ENABLED", False):
        return "Demo cash is off while live trading is on."
    return None


def limits() -> dict[str, Decimal | None]:
    """Per-top-up and balance caps (None = no cap). DEBUG keeps the old 1M ceiling."""
    if settings.DEBUG:
        return {"max_seed": Decimal("1000000"), "max_balance": None}
    return {
        "max_seed": _dec("DEMO_CASH_MAX_SEED", "10000"),
        "max_balance": _dec("DEMO_CASH_MAX_BALANCE", "100000"),
    }


def status() -> dict:
    reason = blocked_reason()
    lim = limits()
    return {
        "enabled": reason is None,
        "reason": reason,
        "max_seed": str(lim["max_seed"]),
        "max_balance": None if lim["max_balance"] is None else str(lim["max_balance"]),
        "disclaimer": "Simulated ledger credit only. TRADΞOS does not hold client funds.",
    }


def seeded_total(cash_account) -> Decimal:
    """All demo cash ever credited to this cash account."""
    total = LedgerEntry.objects.filter(
        account=cash_account, transaction__kind=LedgerTransaction.Kind.SEED,
    ).aggregate(s=Sum("amount"))["s"]
    return max(total or Decimal("0"), Decimal("0"))
