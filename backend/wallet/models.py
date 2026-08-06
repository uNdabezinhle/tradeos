"""Double-entry ledger. No balance columns — balances are always derived."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum


class Account(models.Model):
    class Type(models.TextChoices):
        USER_CASH = "user_cash", "User cash"
        BOT_ALLOCATION = "bot_allocation", "Bot allocation"
        VENUE_SETTLEMENT = "venue_settlement", "Venue settlement"
        FEE_REVENUE = "fee_revenue", "Fee revenue"
        EXTERNAL = "external", "External"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ledger_accounts",
        null=True,
        blank=True,
    )
    type = models.CharField(max_length=32, choices=Type.choices)
    asset = models.CharField(max_length=16, default="USDT")
    label = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "wallet_account"
        unique_together = [("owner", "type", "asset", "label")]

    def __str__(self) -> str:
        return f"{self.type}:{self.asset}:{self.label}"

    @property
    def balance(self) -> Decimal:
        """Derived balance — never stored (ADR-001, FR-011)."""
        total = self.entries.aggregate(s=Sum("amount"))["s"]
        return total if total is not None else Decimal("0")


class LedgerTransaction(models.Model):
    class Kind(models.TextChoices):
        SEED = "seed", "Seed"
        ALLOCATION = "allocation", "Allocation"
        DEALLOCATION = "deallocation", "Deallocation"
        FEE = "fee", "Fee"
        ADJUSTMENT = "adjustment", "Adjustment"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32, choices=Kind.choices)
    reference = models.CharField(max_length=128, unique=True)
    memo = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "wallet_ledgertransaction"


class LedgerEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transaction = models.ForeignKey(
        LedgerTransaction, on_delete=models.PROTECT, related_name="entries"
    )
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="entries")
    amount = models.DecimalField(max_digits=32, decimal_places=12)
    asset = models.CharField(max_length=16)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "wallet_ledgerentry"
        indexes = [models.Index(fields=["account", "created_at"])]
