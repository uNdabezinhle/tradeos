"""Subscription state — no performance fees, subscription only (ADR-009)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Subscription(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELLED = "cancelled", "Cancelled"
        TRIALING = "trialing", "Trialing"

    class Provider(models.TextChoices):
        NONE = "none", "None"
        PAYSTACK = "paystack", "Paystack"
        STRIPE = "stripe", "Stripe"
        MANUAL = "manual", "Manual"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="subscription",
    )
    tier = models.CharField(max_length=32, default="shadow")
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    provider = models.CharField(
        max_length=16, choices=Provider.choices, default=Provider.NONE
    )
    provider_customer_id = models.CharField(max_length=128, blank=True, default="")
    provider_subscription_id = models.CharField(max_length=128, blank=True, default="")
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    billing_interval = models.CharField(
        max_length=16, default="monthly"
    )  # monthly | annual
    # Saved Paystack card for automatic renewals (reusable authorization)
    paystack_authorization_code = models.CharField(max_length=64, blank=True, default="")
    card_last4 = models.CharField(max_length=4, blank=True, default="")
    card_brand = models.CharField(max_length=16, blank=True, default="")
    renewal_attempts = models.PositiveSmallIntegerField(default=0)
    last_renewal_error = models.CharField(max_length=255, blank=True, default="")
    legal_review_acknowledged = models.BooleanField(
        default=False,
        help_text="Internal: counsel review gate before charging real money",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "billing_subscription"

    def __str__(self) -> str:
        return f"{self.user_id}:{self.tier}:{self.status}"

    @property
    def is_paid(self) -> bool:
        return self.tier != "shadow" and self.status in (
            self.Status.ACTIVE,
            self.Status.TRIALING,
        )


class BillingEvent(models.Model):
    """Immutable audit of webhook / checkout events."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="billing_events",
    )
    provider = models.CharField(max_length=16)
    event_type = models.CharField(max_length=64)
    external_id = models.CharField(max_length=128, blank=True, default="")
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_billingevent"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["provider", "external_id"])]


class Invoice(models.Model):
    """Simple invoice record for paid periods (no performance fees)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="invoices",
    )
    tier = models.CharField(max_length=32)
    provider = models.CharField(max_length=16)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=8, default="ZAR")
    reference = models.CharField(max_length=128, unique=True)
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_invoice"
        ordering = ["-created_at"]


RENEWAL_GRACE = timedelta(days=3)


def get_or_create_subscription(user) -> Subscription:
    sub, _ = Subscription.objects.get_or_create(
        user=user,
        defaults={"tier": "shadow", "status": Subscription.Status.ACTIVE},
    )
    return sub


def effective_tier_key(user) -> str:
    try:
        sub = user.subscription
    except Subscription.DoesNotExist:
        # Seat member inherits owner's tier
        membership = (
            DeskMembership.objects.filter(member=user, accepted_at__isnull=False)
            .select_related("owner")
            .first()
        )
        if membership is not None:
            try:
                return effective_tier_key(membership.owner)
            except Exception:
                pass
        return "shadow"
    if sub.status in (Subscription.Status.CANCELLED,):
        if sub.current_period_end and sub.current_period_end > timezone.now():
            return sub.tier
        return "shadow"
    # Paid periods end: after the grace period an unrenewed plan drops to free.
    # (Manual / demo plans have no provider and don't expire.)
    if (sub.provider in (Subscription.Provider.PAYSTACK, Subscription.Provider.STRIPE)
            and sub.current_period_end
            and sub.current_period_end + RENEWAL_GRACE < timezone.now()):
        return "shadow"
    return sub.tier or "shadow"


class DeskMembership(models.Model):
    """Desk tier multi-seat: owner invites members who share the desk plan."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        MEMBER = "member", "Member"
        VIEWER = "viewer", "Viewer"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="desk_owned",
    )
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="desk_memberships",
    )
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    invited_email = models.EmailField(blank=True, default="")
    invited_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "billing_deskmembership"
        unique_together = [("owner", "member")]


class ApiKey(models.Model):
    """Public API keys for Pro/Desk tiers (prefix + hash; secret shown once)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="api_keys",
    )
    name = models.CharField(max_length=64, default="default")
    prefix = models.CharField(max_length=12, db_index=True)
    key_hash = models.CharField(max_length=64)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_apikey"


# ------------------------------------------------------------------ pay-as-you-go
class Purchase(models.Model):
    """A one-off Paystack payment: credit pack, add-on, or a marketplace listing."""

    class Kind(models.TextChoices):
        CREDITS = "credits", "Backtest credits"
        EXTRA_BOTS = "extra_bots", "Extra bot slots"
        FAST_BOTS = "fast_bots", "Fast bots (1m/5m)"
        LISTING = "listing", "Marketplace listing"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="purchases")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    item = models.JSONField(default=dict, blank=True)
    description = models.CharField(max_length=160, blank=True, default="")
    amount_zar = models.DecimalField(max_digits=10, decimal_places=2)
    reference = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    sandbox = models.BooleanField(default=True)
    subaccount = models.CharField(max_length=64, blank=True, default="")
    platform_share_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "billing_purchase"
        ordering = ["-created_at"]


class CreditEntry(models.Model):
    """Backtest credits ledger: +bought, -spent beyond the monthly allowance."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="credit_entries")
    delta = models.IntegerField()
    reason = models.CharField(max_length=48)
    reference = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_creditentry"
        indexes = [models.Index(fields=["user", "created_at"])]


class ComputeUsage(models.Model):
    """Backtest / optimizer runs, counted against the monthly allowance."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="compute_usage")
    kind = models.CharField(max_length=24)
    units = models.PositiveIntegerField()
    paid_units = models.PositiveIntegerField(default=0)  # covered by credits
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_computeusage"
        indexes = [models.Index(fields=["user", "created_at"])]


class AddOn(models.Model):
    """A time-limited add-on (30 days per purchase)."""

    class Kind(models.TextChoices):
        EXTRA_BOTS = "extra_bots", "Extra bot slots"
        FAST_BOTS = "fast_bots", "Fast bots (1m/5m)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="addons")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    quantity = models.PositiveIntegerField(default=1)
    starts_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    reference = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        db_table = "billing_addon"
        indexes = [models.Index(fields=["user", "kind", "expires_at"])]


class ReferralClick(models.Model):
    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="referral_clicks")
    venue = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_referralclick"

