"""Periodic marketplace jobs."""

from __future__ import annotations

from celery import shared_task


@shared_task
def settle_commissions() -> dict:
    """Collect accrued commission from copiers' wallets and pay creators."""
    from marketplace.services import settle_all

    return settle_all()
