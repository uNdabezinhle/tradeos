"""Luno (ZAR) vs Binance (USDT) price gap ("ZAR premium") history and alerts."""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models

ASSETS = (("BTC", "Bitcoin"), ("ETH", "Ether"))


class PremiumSample(models.Model):
    asset = models.CharField(max_length=8, choices=ASSETS)
    luno_bid = models.DecimalField(max_digits=20, decimal_places=4)
    luno_ask = models.DecimalField(max_digits=20, decimal_places=4)
    binance_bid = models.DecimalField(max_digits=20, decimal_places=8)
    binance_ask = models.DecimalField(max_digits=20, decimal_places=8)
    usdtzar_bid = models.DecimalField(max_digits=12, decimal_places=6)
    usdtzar_ask = models.DecimalField(max_digits=12, decimal_places=6)
    # Mid-price premium of Luno over Binance converted at USDT/ZAR, in %.
    premium_pct = models.DecimalField(max_digits=8, decimal_places=4)
    # Gross edge on the bid/ask you'd actually trade, in %, before fees/transfers:
    # buy on Binance, sell on Luno / buy on Luno, sell on Binance.
    edge_sell_luno_pct = models.DecimalField(max_digits=8, decimal_places=4)
    edge_sell_binance_pct = models.DecimalField(max_digits=8, decimal_places=4)
    taken_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-taken_at"]
        indexes = [models.Index(fields=["asset", "-taken_at"])]


class PremiumAlert(models.Model):
    class Direction(models.TextChoices):
        ABOVE = "above", "Premium rises above"
        BELOW = "below", "Premium falls below"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="premium_alerts")
    asset = models.CharField(max_length=8, choices=ASSETS)
    direction = models.CharField(max_length=8, choices=Direction.choices)
    threshold_pct = models.DecimalField(max_digits=6, decimal_places=2)
    active = models.BooleanField(default=True)
    # Re-arms only after the premium crosses back (no repeat alerts every 5 min).
    armed = models.BooleanField(default=True)
    last_fired_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def hit(self, premium: Decimal) -> bool:
        if self.direction == self.Direction.ABOVE:
            return premium >= self.threshold_pct
        return premium <= self.threshold_pct


class WatchAlert(models.Model):
    """Price / indicator alert on a pair, no bot needed. The condition uses the
    strategy builder's rule format (bots/rules.py), evaluated on closed candles."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="watch_alerts")
    venue = models.CharField(max_length=32, default="binance")
    symbol = models.CharField(max_length=32)
    interval = models.CharField(max_length=8, default="1h")
    condition = models.JSONField()
    note = models.CharField(max_length=120, blank=True, default="")
    repeat = models.BooleanField(default=False)  # off: fire once, then switch off
    active = models.BooleanField(default=True)
    armed = models.BooleanField(default=True)  # repeat alerts re-arm when false again
    last_candle_ts = models.BigIntegerField(null=True, blank=True)
    last_fired_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["active", "venue", "symbol", "interval"])]


class EconomicEvent(models.Model):
    """Scheduled market-moving releases (rate decisions, inflation, jobs).
    Bots can pause new entries around high-impact ones."""

    class Region(models.TextChoices):
        ZA = "ZA", "South Africa"
        US = "US", "United States"
        GLOBAL = "GLOBAL", "Global"

    class Impact(models.TextChoices):
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"

    title = models.CharField(max_length=120)
    region = models.CharField(max_length=8, choices=Region.choices)
    impact = models.CharField(max_length=8, choices=Impact.choices, default=Impact.HIGH)
    at = models.DateTimeField(db_index=True)
    source_url = models.URLField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]
        constraints = [models.UniqueConstraint(fields=["title", "at"], name="unique_event")]

    def __str__(self) -> str:
        return f"{self.title} @ {self.at:%Y-%m-%d %H:%M}"
