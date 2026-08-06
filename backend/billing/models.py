"""Subscription state — no performance fees, subscription only (ADR-009)."""

from __future__ import annotations

import uuid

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
