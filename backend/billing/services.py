"""Shared billing activation helpers."""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from billing.enforcement import pause_excess_bots_for_tier
from billing.models import Invoice, Subscription, get_or_create_subscription
from billing.tiers import get_tier

logger = logging.getLogger("billing")


def activate_paid_subscription(
    *,
    user_id,
    tier: str,
    provider: str,
    reference: str,
    amount=None,
    currency: str = "ZAR",
    interval: str = "monthly",
    authorization: dict | None = None,
) -> bool:
    """Start or extend a paid plan. Idempotent per payment reference (Paystack
    retries webhooks). A renewal extends from the current period end."""
    if not user_id:
        return False
    if reference and Invoice.objects.filter(reference=reference).exists():
        return True
    from django.contrib.auth import get_user_model

    User = get_user_model()
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.warning("activate_paid_subscription unknown user %s", user_id)
        return False

    days = 365 if interval == "annual" else 30
    sub = get_or_create_subscription(user)
    old = sub.tier
    new_tier = tier if tier in ("trader", "pro", "desk") else "trader"
    now = timezone.now()
    same_plan = (old == new_tier and sub.current_period_end
                 and sub.current_period_end > now)
    start = sub.current_period_end if same_plan else now
    sub.tier = new_tier
    sub.status = Subscription.Status.ACTIVE
    sub.provider = provider
    sub.billing_interval = interval
    sub.current_period_end = start + timedelta(days=days)
    sub.cancel_at_period_end = False
    sub.renewal_attempts = 0
    sub.last_renewal_error = ""
    auth = authorization or {}
    if auth.get("reusable") and auth.get("authorization_code"):
        sub.paystack_authorization_code = str(auth["authorization_code"])[:64]
        sub.card_last4 = str(auth.get("last4") or "")[:4]
        sub.card_brand = str(auth.get("brand") or auth.get("card_type") or "")[:16]
    sub.save()

    # Invoice
    tier_obj = get_tier(sub.tier)
    if amount is not None:
        # Paystack kobo / Stripe cents
        dec = Decimal(str(amount)) / Decimal("100")
    else:
        dec = Decimal(
            tier_obj.price_zar_monthly
            if currency.upper() == "ZAR"
            else tier_obj.price_usd_monthly
        )
    Invoice.objects.get_or_create(
        reference=reference or f"inv-{user.id}-{timezone.now().timestamp()}",
        defaults={
            "user": user,
            "tier": sub.tier,
            "provider": provider,
            "amount": dec,
            "currency": currency.upper(),
            "period_start": start,
            "period_end": sub.current_period_end,
        },
    )
    if old != sub.tier:
        pause_excess_bots_for_tier(user, sub.tier)
    return True
