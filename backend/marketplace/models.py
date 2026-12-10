"""Bot marketplace: creators share a bot's setup; others copy it and pay the
creator a commission on profits."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class Listing(models.Model):
    """A published bot setup. The source bot keeps running for its owner and
    its live record is what buyers see (never self-reported numbers)."""

    class Status(models.TextChoices):
        PUBLISHED = "published", "Published"
        UNLISTED = "unlisted", "Unlisted"  # hidden from browse; existing copies keep running

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="listings"
    )
    bot = models.OneToOneField("bots.Bot", on_delete=models.CASCADE, related_name="listing")
    title = models.CharField(max_length=80)
    description = models.TextField(max_length=2000, blank=True, default="")
    # The creator's commission: % of a copier's profits above their high-water mark.
    commission_pct = models.DecimalField(max_digits=5, decimal_places=2)
    # False = copiers can run the strategy but can't see or change its parameters.
    reveal_params = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PUBLISHED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.title} ({self.commission_pct}%)"


class CommissionCharge(models.Model):
    """One commission accrual: profit above the copier's high-water mark × rate.

    Only LIVE copies accrue real charges. Settlement moves the commission from
    the copier's wallet cash to the creator (minus the platform share) through
    the double-entry ledger; a charge stays ACCRUED until the copier's wallet
    can cover it.
    """

    class Status(models.TextChoices):
        ACCRUED = "accrued", "Accrued"
        SETTLED = "settled", "Settled"
        WAIVED = "waived", "Waived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(Listing, on_delete=models.PROTECT, related_name="charges")
    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="commissions_earned"
    )
    subscriber = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="commissions_owed"
    )
    bot = models.ForeignKey("bots.Bot", on_delete=models.PROTECT, related_name="commission_charges")
    profit_base = models.DecimalField(max_digits=32, decimal_places=12)
    rate_pct = models.DecimalField(max_digits=5, decimal_places=2)
    commission = models.DecimalField(max_digits=32, decimal_places=12)
    platform_fee = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    creator_amount = models.DecimalField(max_digits=32, decimal_places=12)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACCRUED)
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    # Failed collection attempts (e.g. not enough wallet cash) and why.
    attempts = models.PositiveIntegerField(default=0)
    last_failure = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["creator", "status"]),
                   models.Index(fields=["subscriber", "status"])]
