from __future__ import annotations

from celery import shared_task


@shared_task
def advance_competitions() -> dict:
    """Start competitions whose start time has passed and close finished ones."""
    from competitions.models import Competition
    from competitions.services import advance

    changed = {}
    for c in Competition.objects.exclude(phase=Competition.Phase.FINISHED):
        new = advance(c)
        if new:
            changed[str(c.id)] = new
    return changed
