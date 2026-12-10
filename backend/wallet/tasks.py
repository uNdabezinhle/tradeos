"""Periodic wallet jobs."""

from __future__ import annotations

from celery import shared_task


@shared_task
def expire_stale_deposits() -> int:
    from wallet.funding import expire_stale_deposits as run

    return run()
