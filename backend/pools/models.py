"""Community (pooled) bots: many members fund one bot and own units of it.

Accounting is unit-based, like a unit trust: every contribution buys units at
the pool's current value per unit (NAV/unit), and every withdrawal sells them
back at the same price. A member's equity is units × NAV/unit, so profit and
loss is shared in proportion to ownership, whenever each member joined.
"""

from __future__ import annotations

import secrets
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models

ZERO = Decimal("0")


def _invite_code() -> str:
    return secrets.token_urlsafe(9)


class Pool(models.Model):
    class Kind(models.TextChoices):
        SOCIETY = "society", "Society (invite only)"
        PUBLIC = "public", "Public"

    class Status(models.TextChoices):
        OPEN = "open", "Open"  # accepting contributions
        CLOSED = "closed", "Closed to new money"
        PAUSED = "paused", "Paused by loss limit or vote"
        WOUND_UP = "wound_up", "Wound up"

    class Dealing(models.TextChoices):
        INSTANT = "instant", "Instant (demo only)"
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80)
    description = models.TextField(max_length=2000, blank=True, default="")
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.SOCIETY)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="managed_pools"
    )
    bot = models.OneToOneField("bots.Bot", on_delete=models.PROTECT, related_name="pool")
    invite_code = models.CharField(max_length=32, default=_invite_code, unique=True)

    # Rules (set at creation; later changes go through a members' vote)
    min_contribution = models.DecimalField(max_digits=20, decimal_places=2, default=Decimal("50"))
    max_members = models.PositiveIntegerField(default=50)
    performance_fee_pct = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    max_loss_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("20"))
    dealing = models.CharField(max_length=16, choices=Dealing.choices, default=Dealing.DAILY)
    vote_threshold_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("50"))

    # Unit accounting
    units_outstanding = models.DecimalField(max_digits=32, decimal_places=8, default=ZERO)
    nav_per_unit = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal("1"))
    hwm_nav_per_unit = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal("1"))
    peak_nav_per_unit = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal("1"))
    last_dealing_at = models.DateTimeField(null=True, blank=True)
    next_dealing_at = models.DateTimeField(null=True, blank=True)
    real_money = models.BooleanField(default=False)  # only with POOLS_LIVE_ENABLED + legal

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.name


class PoolMember(models.Model):
    class Role(models.TextChoices):
        MANAGER = "manager", "Manager"
        MEMBER = "member", "Member"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pool = models.ForeignKey(Pool, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pool_memberships"
    )
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    units = models.DecimalField(max_digits=32, decimal_places=8, default=ZERO)
    contributed = models.DecimalField(max_digits=20, decimal_places=2, default=ZERO)
    withdrawn = models.DecimalField(max_digits=20, decimal_places=2, default=ZERO)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("pool", "user")]


class PoolTransaction(models.Model):
    """Every movement of money or units, in order. Members can audit the pool."""

    class Kind(models.TextChoices):
        CONTRIBUTE = "contribute", "Contribution"
        WITHDRAW = "withdraw", "Withdrawal"
        FEE = "fee", "Manager performance fee"
        REFUND = "refund", "Refund"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending next dealing"
        SETTLED = "settled", "Settled"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pool = models.ForeignKey(Pool, on_delete=models.CASCADE, related_name="transactions")
    member = models.ForeignKey(PoolMember, on_delete=models.PROTECT, related_name="transactions",
                               null=True, blank=True)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    amount = models.DecimalField(max_digits=20, decimal_places=8, default=ZERO)  # cash
    units = models.DecimalField(max_digits=32, decimal_places=8, default=ZERO)
    nav_per_unit = models.DecimalField(max_digits=32, decimal_places=8, null=True, blank=True)
    note = models.CharField(max_length=255, blank=True, default="")
    requested_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["requested_at"]


class PoolNav(models.Model):
    """Value per unit at each dealing — the pool's performance history."""

    pool = models.ForeignKey(Pool, on_delete=models.CASCADE, related_name="nav_history")
    equity = models.DecimalField(max_digits=32, decimal_places=8)
    units = models.DecimalField(max_digits=32, decimal_places=8)
    nav_per_unit = models.DecimalField(max_digits=32, decimal_places=8)
    taken_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["taken_at"]


class Proposal(models.Model):
    class Kind(models.TextChoices):
        PAUSE = "pause", "Pause trading"
        RESUME = "resume", "Resume trading"
        CHANGE_STRATEGY = "change_strategy", "Change strategy or settings"
        CHANGE_RISK = "change_risk", "Change risk limits"
        CHANGE_FEE = "change_fee", "Change performance fee"
        WIND_UP = "wind_up", "Wind up the pool"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PASSED = "passed", "Passed"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pool = models.ForeignKey(Pool, on_delete=models.CASCADE, related_name="proposals")
    proposer = models.ForeignKey(PoolMember, on_delete=models.PROTECT, related_name="proposals")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    payload = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=500, blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Vote(models.Model):
    proposal = models.ForeignKey(Proposal, on_delete=models.CASCADE, related_name="votes")
    member = models.ForeignKey(PoolMember, on_delete=models.CASCADE, related_name="votes")
    approve = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("proposal", "member")]
