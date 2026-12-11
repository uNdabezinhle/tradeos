"""Demo-wallet trading contests with rankings. No money changes hands."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class Competition(models.Model):
    class Metric(models.TextChoices):
        RETURN = "return", "Total return"
        CALMAR = "calmar", "Return ÷ max drawdown"

    class Phase(models.TextChoices):
        UPCOMING = "upcoming", "Upcoming"
        ACTIVE = "active", "Active"
        FINISHED = "finished", "Finished"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80)
    description = models.TextField(max_length=2000, blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    # Real prices with simulated fills (shadow), the same for every entrant.
    venue = models.CharField(max_length=32, default="binance")
    symbols = models.JSONField(default=list)  # allowed pairs; empty = any listed pair
    intervals = models.JSONField(default=list)  # allowed intervals; empty = any
    starting_balance = models.DecimalField(max_digits=20, decimal_places=2,
                                           default=Decimal("10000"))
    metric = models.CharField(max_length=8, choices=Metric.choices, default=Metric.RETURN)
    min_trades = models.PositiveIntegerField(default=3)
    max_entries = models.PositiveIntegerField(default=500)
    phase = models.CharField(max_length=10, choices=Phase.choices, default=Phase.UPCOMING)
    final_standings = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at"]

    def __str__(self) -> str:
        return self.name


class Entry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE,
                                    related_name="entries")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="competition_entries")
    bot = models.OneToOneField("bots.Bot", on_delete=models.CASCADE,
                               related_name="competition_entry")
    nickname = models.CharField(max_length=32)
    reveal_strategy = models.BooleanField(default=False)
    final_rank = models.PositiveIntegerField(null=True, blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["competition", "user"], name="one_entry_per_user"),
            models.UniqueConstraint(fields=["competition", "nickname"], name="unique_nickname"),
        ]
