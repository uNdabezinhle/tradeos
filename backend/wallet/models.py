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
        # Money on its way out (withdrawal requested, transfer not yet confirmed).
        HOLD = "hold", "Hold"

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
        DEPOSIT = "deposit", "Deposit"
        WITHDRAWAL = "withdrawal", "Withdrawal"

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


# --------------------------------------------------------------------------- funding
class Deposit(models.Model):
    """A top-up paid in ZAR through Paystack and credited to wallet cash in USDT
    at the rate quoted when the payment started."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CREDITED = "credited", "Credited"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                             related_name="deposits")
    provider = models.CharField(max_length=16, default="paystack")
    reference = models.CharField(max_length=64, unique=True)
    amount_zar = models.DecimalField(max_digits=14, decimal_places=2)
    rate_zar_per_usdt = models.DecimalField(max_digits=14, decimal_places=6)
    amount_usdt = models.DecimalField(max_digits=32, decimal_places=8)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    sandbox = models.BooleanField(default=True)
    failure = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    credited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]


class PayoutMethod(models.Model):
    """A bank account registered with Paystack as a transfer recipient. Only
    the recipient code and the last four digits are kept here."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="payout_methods")
    provider = models.CharField(max_length=16, default="paystack")
    recipient_code = models.CharField(max_length=64)
    bank_name = models.CharField(max_length=128, blank=True, default="")
    account_name = models.CharField(max_length=128, blank=True, default="")
    account_last4 = models.CharField(max_length=4)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Withdrawal(models.Model):
    """Wallet cash paid out to a bank account. Funds are held when requested,
    paid by Paystack transfer once staff approve, and returned on failure."""

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        PROCESSING = "processing", "Processing"  # transfer sent, awaiting result
        PAID = "paid", "Paid"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                             related_name="withdrawals")
    payout_method = models.ForeignKey(PayoutMethod, on_delete=models.PROTECT,
                                      related_name="withdrawals")
    amount_usdt = models.DecimalField(max_digits=32, decimal_places=8)
    rate_zar_per_usdt = models.DecimalField(max_digits=14, decimal_places=6)
    amount_zar = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=16, choices=Status.choices,
                              default=Status.REQUESTED)
    sandbox = models.BooleanField(default=True)
    transfer_code = models.CharField(max_length=64, blank=True, default="")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="+")
    note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"]),
                   models.Index(fields=["user", "-created_at"])]

    @property
    def reference(self) -> str:
        return f"wd_{self.id.hex}"
