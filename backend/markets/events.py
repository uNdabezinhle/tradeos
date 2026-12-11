"""News pause: block new entries around high-impact scheduled events."""

from __future__ import annotations

from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from markets.models import EconomicEvent

PREFIX = "News pause"
MAX_WINDOW = 24 * 60


def _window_events(minutes: int):
    """High-impact events whose ±minutes window contains now (cached 60 s)."""
    key = f"news:window:{minutes}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    now = timezone.now()
    span = timedelta(minutes=minutes)
    rows = list(EconomicEvent.objects.filter(
        impact=EconomicEvent.Impact.HIGH, at__gte=now - span, at__lte=now + span,
    ).values("title", "region", "at"))
    cache.set(key, rows, 60)
    return rows


def entry_block_reason(bot) -> str | None:
    minutes = getattr(bot, "news_pause_minutes", None)
    if not minutes:
        return None
    regions = set(bot.news_pause_regions or [])
    for ev in _window_events(int(minutes)):
        if regions and ev["region"] not in regions and ev["region"] != "GLOBAL":
            continue
        local = timezone.localtime(ev["at"]).strftime("%d %b %H:%M")
        return (f"{PREFIX}: {ev['title']} at {local}; no new entries "
                f"{minutes} min either side.")
    return None


def upcoming(days: int = 30, regions: list[str] | None = None):
    now = timezone.now()
    qs = EconomicEvent.objects.filter(at__gte=now - timedelta(hours=2),
                                      at__lte=now + timedelta(days=days))
    if regions:
        qs = qs.filter(region__in=[*regions, "GLOBAL"])
    return qs
