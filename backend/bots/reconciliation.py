"""
Position reconciliation — detect divergence between our books and the venue (E8-04).
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from accounts.crypto import decrypt_credentials
from bots.live_gates import LiveGateError, assert_credential_for_live
from bots.models import Bot, Position
from brokers.registry import build_adapter

logger = logging.getLogger("bots.reconciliation")


def reconcile_bot(bot: Bot) -> dict[str, Any]:
    """
    Compare local position quantity to venue free balance of base asset.
    Returns divergence report; does not auto-correct (operator decision).
    """
    if bot.execution_mode != Bot.ExecutionMode.LIVE:
        return {
            "ok": True,
            "skipped": True,
            "reason": "Reconciliation only applies to LIVE bots",
        }

    try:
        cred = assert_credential_for_live(bot.owner, bot.venue)
    except LiveGateError as exc:
        return {"ok": False, "error": str(exc), "code": exc.code}

    secrets = decrypt_credentials(bytes(cred.ciphertext))
    adapter = build_adapter(
        bot.venue,
        "live",
        api_key=secrets["api_key"],
        api_secret=secrets["api_secret"],
        extra=secrets.get("extra"),
    )

    import asyncio

    async def _fetch():
        try:
            # Futures: the signed position (negative = short), not a wallet balance.
            if hasattr(adapter, "position_amount"):
                return await adapter.position_amount(bot.symbol), None
            return None, await adapter.get_balances()
        finally:
            aclose = getattr(adapter, "aclose", None)
            if callable(aclose):
                await aclose()

    try:
        position_qty, balances = asyncio.run(_fetch())
    except Exception as exc:
        logger.exception("Reconcile balance fetch failed")
        return {"ok": False, "error": str(exc)[:200]}

    base = bot.symbol.split("/")[0] if "/" in bot.symbol else bot.symbol
    venue_qty = position_qty if position_qty is not None else balances.get(base, Decimal("0"))
    pos = Position.objects.filter(bot=bot, symbol=bot.symbol).first()
    local_qty = pos.quantity if pos else Decimal("0")
    delta = venue_qty - local_qty
    # Tolerance: tiny dust
    tolerance = Decimal("0.00000001")
    diverged = abs(delta) > tolerance

    report = {
        "ok": not diverged,
        "bot_id": str(bot.id),
        "symbol": bot.symbol,
        "base": base,
        "local_quantity": str(local_qty),
        "venue_quantity": str(venue_qty),
        "delta": str(delta),
        "diverged": diverged,
    }
    if diverged:
        logger.warning("Reconciliation divergence bot=%s delta=%s", bot.id, delta)
        bot.last_error = f"Reconciliation divergence: local={local_qty} venue={venue_qty}"
        bot.save(update_fields=["last_error", "updated_at"])
    return report
