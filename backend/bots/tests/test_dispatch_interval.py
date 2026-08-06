"""Interval-aware tick dispatch."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone

from bots.models import Bot
from bots.tasks import dispatch_ticks

User = get_user_model()


@pytest.mark.django_db
def test_dispatch_skips_recent_1h_bot(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    cache.delete("global_beat_paused")
    user = User.objects.create_user(email="disp@example.co.za", password="SecurePass1234!")
    bot = Bot.objects.create(
        owner=user,
        name="hourly",
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        interval="1h",
        status=Bot.Status.RUNNING,
        last_tick_at=timezone.now() - timedelta(minutes=10),
        allocation=Decimal("1000"),
    )
    result = dispatch_ticks()
    assert result["skipped_not_due"] >= 1
    # Force due
    bot.last_tick_at = timezone.now() - timedelta(hours=2)
    bot.save(update_fields=["last_tick_at"])
    result2 = dispatch_ticks()
    assert result2["dispatched"] >= 1


@pytest.mark.django_db
def test_dispatch_respects_beat_pause():
    cache.set("global_beat_paused", "1")
    result = dispatch_ticks()
    assert result.get("paused") is True
    cache.delete("global_beat_paused")
