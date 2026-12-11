from __future__ import annotations

from celery import shared_task


@shared_task
def sample_premium() -> int:
    from markets.premium import sample

    return len(sample())


@shared_task
def prune_premium() -> int:
    from markets.premium import prune

    return prune()
