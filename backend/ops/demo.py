"""Partner demo readiness signals."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.cache import cache


def demo_status() -> dict[str, Any]:
    beat_paused = bool(cache.get("global_beat_paused"))
    eager = bool(getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False))
    warnings: list[str] = []

    if beat_paused:
        warnings.append(
            "Celery beat dispatch is PAUSED (kill switch). "
            "Run: python manage.py pause_beat --resume"
        )
    if eager and settings.DEBUG:
        warnings.append(
            "CELERY_TASK_ALWAYS_EAGER is on — scheduled ticks only run when tasks "
            "are invoked inline. For partner demos start worker+beat via "
            "scripts/dev_demo.ps1 or docker compose."
        )
    if not getattr(settings, "CREDENTIAL_KEY", "") and not settings.DEBUG:
        warnings.append("CREDENTIAL_KEY is empty — venue credentials cannot be stored safely.")

    checklist = [
        {
            "id": "seed_cash",
            "title": "Seed demo cash",
            "hint": "Wallet → Seed demo cash (bookkeeping only, not real money)",
        },
        {
            "id": "create_shadow_bot",
            "title": "Create a SHADOW bot",
            "hint": "New bot wizard — leave mode on SHADOW",
        },
        {
            "id": "allocate",
            "title": "Allocate capital",
            "hint": "Bot detail → Allocate",
        },
        {
            "id": "start_bot",
            "title": "Start the bot",
            "hint": "Bot detail → Start (immediate tick in DEBUG)",
        },
        {
            "id": "backtest",
            "title": "Run a backtest",
            "hint": "Backtest tab — results are SIMULATED, not a forecast",
        },
    ]

    return {
        "ok": not beat_paused,
        "environment": "debug" if settings.DEBUG else "production-like",
        "beat_paused": beat_paused,
        "celery_task_always_eager": eager,
        "live_trading_enabled": getattr(settings, "LIVE_TRADING_ENABLED", False),
        "legal_live_approved": getattr(settings, "LEGAL_LIVE_APPROVED", False),
        "billing_enabled": getattr(settings, "BILLING_ENABLED", False),
        "paystack_sandbox_mode": getattr(settings, "PAYSTACK_SANDBOX", False),
        "warnings": warnings,
        "partner_checklist": checklist,
        "disclaimer": (
            "TRADΞOS does not guarantee returns. Shadow and simulated results "
            "are not indicative of future performance. We do not hold client funds."
        ),
    }


def user_checklist_progress(user) -> list[dict[str, Any]]:
    """Map checklist items to completion for the authenticated user."""
    from bots.models import Bot
    from wallet.services import account_balance, ensure_cash_account

    cash = ensure_cash_account(user)
    has_cash = account_balance(cash) > 0
    bots = Bot.objects.filter(owner=user)
    has_bot = bots.exists()
    has_alloc = bots.filter(allocation__gt=0).exists()
    has_started = bots.exclude(status=Bot.Status.DRAFT).exists()
    # Backtest is client-side history; approximate: any equity snapshot means they ticked
    has_tick = bots.filter(last_tick_at__isnull=False).exists()

    done = {
        "seed_cash": has_cash,
        "create_shadow_bot": has_bot,
        "allocate": has_alloc,
        "start_bot": has_started or has_tick,
        "backtest": False,  # filled by client preference or left as optional
    }
    base = demo_status()["partner_checklist"]
    out = []
    for item in base:
        out.append({**item, "done": bool(done.get(item["id"]))})
    out[-1]["done"] = has_tick  # encourage at least one tick as proxy for engagement
    out[-1]["title"] = "See a tick or backtest"
    out[-1]["hint"] = "Start a bot or run Backtest (SIMULATED label)"
    return out
