"""Full market lists per venue, refreshed from the venues themselves.

Public venues (Binance, Binance futures, Luno, paper) are shared rows with
``owner`` NULL. MetaTrader and Alpaca lists depend on the user's own broker
account, so those rows belong to that user.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class VenueMarket(models.Model):
    venue = models.CharField(max_length=32)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.CASCADE, related_name="venue_markets")
    symbol = models.CharField(max_length=40)  # app form, BASE/QUOTE
    base = models.CharField(max_length=24)
    quote = models.CharField(max_length=12)
    name = models.CharField(max_length=128, blank=True, default="")
    category = models.CharField(max_length=48, blank=True, default="")
    venue_symbol = models.CharField(max_length=40, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "brokers_venuemarket"
        constraints = [
            models.UniqueConstraint(fields=["venue", "owner", "symbol"],
                                    name="uniq_venue_owner_symbol"),
        ]
        indexes = [models.Index(fields=["venue", "owner", "category"])]

    def as_dict(self) -> dict:
        return {"symbol": self.symbol, "base": self.base, "quote": self.quote,
                "name": self.name, "category": self.category}


class MarketSync(models.Model):
    """When a venue's list (shared or per user) was last refreshed, and how it went."""

    venue = models.CharField(max_length=32)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.CASCADE, related_name="market_syncs")
    synced_at = models.DateTimeField(null=True, blank=True)
    count = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=False)
    detail = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        db_table = "brokers_marketsync"
        constraints = [
            models.UniqueConstraint(fields=["venue", "owner"], name="uniq_marketsync"),
        ]
