"""Pay-as-you-go: one Paystack checkout flow for credit packs, add-ons and paid
marketplace listings; monthly backtest allowances; subscription renewals.

Mode (same Paystack account as subscriptions):
  off      no Paystack key: nothing can be bought, and the paywalls below stay
           OFF so nobody hits a limit they can't pay to lift
  sandbox  test key (sk_test_) or PAYSTACK_SANDBOX: full flow, test cards
  live     BILLING_ENABLED and a live key (sk_live_)

Paywalls that switch on with payments: backtest credits beyond the monthly
allowance, and 1m/5m bots on Shadow/Trader without the Fast bots add-on.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from billing import providers
from billing.models import AddOn, ComputeUsage, CreditEntry, Purchase

# ------------------------------------------------------------------ catalogue
CREDIT_PACKS = {
    "credits_100": {"credits": 100, "price_zar": 49, "label": "100 credits"},
    "credits_500": {"credits": 500, "price_zar": 199, "label": "500 credits"},
    "credits_2000": {"credits": 2000, "price_zar": 599, "label": "2,000 credits"},
}
ADDONS = {
    "extra_bots": {"price_zar": 49, "label": "Extra bot slot",
                   "detail": "+1 bot (and +1 live bot on plans with live trading) for 30 days",
                   "max_quantity": 20},
    "fast_bots": {"price_zar": 99, "label": "Fast bots",
                  "detail": "1-minute and 5-minute bots for 30 days (included in Pro and Desk)",
                  "max_quantity": 1},
}
ADDON_DAYS = 30
# Free backtest units per calendar month by plan (None = unlimited)
ALLOWANCE = {"shadow": 30, "trader": 300, "pro": 2000, "desk": None}
COSTS = {"backtest": 1, "grid": 5, "optimize": 10, "walk_forward": 10}
FAST_INCLUDED = {"pro", "desk"}


class PaymentError(Exception):
    def __init__(self, message: str, code: str = "payment_error"):
        super().__init__(message)
        self.code = code


class PaymentRequired(PaymentError):
    pass


# ------------------------------------------------------------------ mode
def mode() -> str:
    secret = providers.paystack_secret()
    if getattr(settings, "BILLING_ENABLED", False) and secret.startswith("sk_live_"):
        return "live"
    if providers.paystack_is_test_key() or getattr(settings, "PAYSTACK_SANDBOX", False):
        return "sandbox"
    return "off"


def paywalls_on() -> bool:
    return mode() != "off"


def _tier_key(user) -> str:
    from billing.models import effective_tier_key, get_or_create_subscription

    get_or_create_subscription(user)
    return effective_tier_key(user)


# ------------------------------------------------------------------ purchases
def start_purchase(user, kind: str, *, item: dict, amount_zar: Decimal, description: str,
                   subaccount: str = "", platform_share_pct: Decimal = Decimal("0"),
                   callback_url: str = "") -> tuple[Purchase, str]:
    m = mode()
    if m == "off":
        raise PaymentError("Payments aren't switched on yet.", "payments_off")
    amount_zar = Decimal(str(amount_zar)).quantize(Decimal("0.01"))
    if amount_zar <= 0:
        raise PaymentError("Nothing to pay for.", "bad_amount")
    p = Purchase.objects.create(
        user=user, kind=kind, item=item, description=description[:160],
        amount_zar=amount_zar, reference=f"pur_{uuid.uuid4().hex}", sandbox=(m != "live"),
        subaccount=subaccount, platform_share_pct=platform_share_pct,
    )
    result = providers.paystack_initialize(
        email=user.email, amount_kobo=int(amount_zar * 100), reference=p.reference,
        metadata={"purpose": f"purchase:{kind}", "purchase_id": str(p.id),
                  "user_id": str(user.id)},
        callback_url=callback_url, subaccount=subaccount,
    )
    url = (result.get("data") or {}).get("authorization_url")
    if not result.get("status") or not url:
        p.status = Purchase.Status.FAILED
        p.save(update_fields=["status"])
        raise PaymentError(str(result.get("message") or "Could not start the payment."),
                           "provider_error")
    return p, url


def confirm_purchase(reference: str, data: dict[str, Any]) -> Purchase | None:
    """Fulfil a purchase from a verified Paystack transaction. Idempotent; checks
    the amount and currency against what was quoted."""
    with transaction.atomic():
        p = Purchase.objects.select_for_update().filter(reference=reference).first()
        if p is None or p.status == Purchase.Status.PAID:
            return p
        ok = (str(data.get("status")) == "success"
              and str(data.get("currency", "ZAR")).upper() == "ZAR"
              and int(data.get("amount") or 0) == int(p.amount_zar * 100))
        if not ok:
            p.status = Purchase.Status.FAILED
            p.save(update_fields=["status"])
            return p
        p.status = Purchase.Status.PAID
        p.paid_at = timezone.now()
        p.save(update_fields=["status", "paid_at"])
        _fulfil(p)
    _notify_paid(p)
    return p


def verify_purchase(user, reference: str) -> Purchase:
    p = Purchase.objects.filter(reference=reference, user=user).first()
    if p is None:
        raise PaymentError("Payment not found.", "not_found")
    if p.status == Purchase.Status.PAID:
        return p
    res = providers.paystack_verify(reference)
    data = res.get("data") or {}
    if not res.get("status") or str(data.get("status")) != "success":
        raise PaymentError("Paystack hasn't confirmed this payment yet.", "not_paid")
    return confirm_purchase(reference, data)


def _fulfil(p: Purchase) -> None:
    now = timezone.now()
    if p.kind == Purchase.Kind.CREDITS:
        CreditEntry.objects.create(user=p.user, delta=int(p.item.get("credits", 0)),
                                   reason="purchase", reference=p.reference)
    elif p.kind in (Purchase.Kind.EXTRA_BOTS, Purchase.Kind.FAST_BOTS):
        latest = (AddOn.objects.filter(user=p.user, kind=p.kind, expires_at__gt=now)
                  .order_by("-expires_at").first())
        # Fast bots: renewing extends the current period. Extra slots stack now.
        start = latest.expires_at if (latest and p.kind == Purchase.Kind.FAST_BOTS) else now
        AddOn.objects.create(user=p.user, kind=p.kind,
                             quantity=int(p.item.get("quantity", 1)), starts_at=start,
                             expires_at=start + timedelta(days=ADDON_DAYS),
                             reference=p.reference)
    elif p.kind == Purchase.Kind.LISTING:
        from marketplace.models import Listing, ListingAccess

        listing = Listing.objects.filter(id=p.item.get("listing_id")).first()
        if listing is None:
            return
        access, _ = ListingAccess.objects.get_or_create(listing=listing, user=p.user)
        if p.item.get("price_type") == "monthly":
            base = access.expires_at if access.expires_at and access.expires_at > now else now
            if access.expires_at is None and access.pk and access.last_reference:
                return  # already owns it outright
            access.expires_at = base + timedelta(days=ADDON_DAYS)
        else:
            access.expires_at = None
        access.last_reference = p.reference
        access.save()


def _notify_paid(p: Purchase) -> None:
    try:
        from notifications.models import Kind
        from notifications.services import notify

        notify(p.user, Kind.SYSTEM, f"Payment received: {p.description}",
               f"R{p.amount_zar} paid{' (test mode)' if p.sandbox else ''}.",
               data={"purchase": p.reference})
    except Exception:
        pass


# ------------------------------------------------------------------ credits
def credit_balance(user) -> int:
    return int(CreditEntry.objects.filter(user=user).aggregate(s=Sum("delta"))["s"] or 0)


def _month_start():
    now = timezone.now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def allowance_status(user) -> dict[str, Any]:
    allowance = ALLOWANCE.get(_tier_key(user), ALLOWANCE["shadow"])
    used = int(ComputeUsage.objects.filter(user=user, created_at__gte=_month_start())
               .aggregate(s=Sum("units"))["s"] or 0)
    paid = int(ComputeUsage.objects.filter(user=user, created_at__gte=_month_start())
               .aggregate(s=Sum("paid_units"))["s"] or 0)
    free_used = used - paid
    return {
        "allowance": allowance,
        "used": free_used,
        "remaining": None if allowance is None else max(0, allowance - free_used),
        "credits": credit_balance(user),
        "costs": COSTS,
        "metered": paywalls_on(),
    }


def charge_compute(user, kind: str) -> dict[str, Any]:
    """Count a backtest-type run. Uses the monthly allowance first, then credits.
    Raises PaymentRequired when neither covers it (only while payments are on)."""
    units = COSTS.get(kind, 1)
    if not paywalls_on():
        return {"charged": 0, "metered": False}
    with transaction.atomic():
        # Serialise one user's runs so two tabs can't overspend
        from django.contrib.auth import get_user_model

        get_user_model().objects.select_for_update().filter(pk=user.pk).first()
        st = allowance_status(user)
        free = units if st["remaining"] is None else min(units, st["remaining"])
        paid = units - free
        if paid and st["credits"] < paid:
            raise PaymentRequired(
                f"This run needs {units} credit(s) and your monthly allowance is used up. "
                "Buy a credit pack or upgrade your plan.", "credits_required")
        usage = ComputeUsage.objects.create(user=user, kind=kind, units=units, paid_units=paid)
        if paid:
            CreditEntry.objects.create(user=user, delta=-paid, reason=f"spend:{kind}",
                                       reference=f"usage:{usage.id}")
    return {"charged": paid, "metered": True, "usage_id": usage.id}


def refund_compute(usage_id: int) -> None:
    """Undo a charge for a run that was rejected (bad input, server error)."""
    usage = ComputeUsage.objects.filter(id=usage_id).first()
    if usage is None:
        return
    if usage.paid_units:
        CreditEntry.objects.create(user=usage.user, delta=usage.paid_units,
                                   reason="refund", reference=f"usage:{usage.id}")
    usage.delete()


def metered(kind: str):
    """View decorator: charge a backtest-type run; 402 if it can't be paid for;
    refund if the view rejects the request."""
    from functools import wraps

    def deco(fn):
        @wraps(fn)
        def inner(request, *args, **kwargs):
            from rest_framework import status as http
            from rest_framework.response import Response

            try:
                charged = charge_compute(request.user, kind)
            except PaymentRequired as exc:
                return Response({"detail": str(exc), "code": exc.code},
                                status=http.HTTP_402_PAYMENT_REQUIRED)
            resp = fn(request, *args, **kwargs)
            if charged.get("usage_id") and getattr(resp, "status_code", 200) >= 400:
                refund_compute(charged["usage_id"])
            return resp

        return inner

    return deco


# ------------------------------------------------------------------ add-ons
def extra_bot_slots(user) -> int:
    now = timezone.now()
    return int(AddOn.objects.filter(user=user, kind=AddOn.Kind.EXTRA_BOTS, starts_at__lte=now,
                                    expires_at__gt=now)
               .aggregate(s=Sum("quantity"))["s"] or 0)


def has_fast_bots(user) -> bool:
    if _tier_key(user) in FAST_INCLUDED:
        return True
    now = timezone.now()
    return AddOn.objects.filter(user=user, kind=AddOn.Kind.FAST_BOTS, starts_at__lte=now,
                                expires_at__gt=now).exists()


def assert_interval_allowed(user, interval: str) -> None:
    from brokers.markets import SCALP_INTERVALS

    if interval in SCALP_INTERVALS and paywalls_on() and not has_fast_bots(user):
        raise PaymentRequired(
            "1-minute and 5-minute bots need the Fast bots add-on, or the Pro plan.",
            "fast_bots_required")


def active_addons(user) -> list[dict[str, Any]]:
    now = timezone.now()
    rows = AddOn.objects.filter(user=user, expires_at__gt=now).order_by("expires_at")
    return [{"kind": a.kind, "quantity": a.quantity, "starts_at": a.starts_at,
             "expires_at": a.expires_at} for a in rows]


# ------------------------------------------------------------------ renewals
def _sub_price_zar(sub) -> int:
    from billing.tiers import get_tier

    tier = get_tier(sub.tier)
    return tier.price_zar_monthly * (10 if sub.billing_interval == "annual" else 1)


def renew_due_subscriptions() -> dict[str, int]:
    """Charge saved cards for paid plans ending within a day; lapse plans past
    the grace period (pause bots over the free limits)."""
    from billing.enforcement import pause_excess_bots_for_tier
    from billing.models import RENEWAL_GRACE, Subscription

    now = timezone.now()
    out = {"renewed": 0, "failed": 0, "lapsed": 0}
    due = Subscription.objects.filter(
        provider=Subscription.Provider.PAYSTACK, cancel_at_period_end=False,
        status__in=[Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE],
        current_period_end__lte=now + timedelta(days=1),
        current_period_end__gt=now - RENEWAL_GRACE,
    ).exclude(paystack_authorization_code="").exclude(tier="shadow")
    for sub in due:
        if sub.renewal_attempts >= 3:
            continue
        reference = f"ren_{sub.user_id.hex[:8]}_{uuid.uuid4().hex[:12]}"
        price = _sub_price_zar(sub)
        res = providers.paystack_charge_authorization(
            email=sub.user.email, amount_kobo=price * 100,
            authorization_code=sub.paystack_authorization_code, reference=reference,
            metadata={"user_id": str(sub.user_id), "tier": sub.tier,
                      "interval": sub.billing_interval, "renewal": True})
        data = res.get("data") or {}
        if res.get("status") and str(data.get("status")) == "success":
            from billing.services import activate_paid_subscription

            activate_paid_subscription(user_id=sub.user_id, tier=sub.tier, provider="paystack",
                                       reference=reference, amount=price * 100,
                                       interval=sub.billing_interval)
            out["renewed"] += 1
        else:
            sub.renewal_attempts += 1
            sub.last_renewal_error = str(res.get("message") or data.get("gateway_response")
                                         or "Card declined")[:255]
            sub.status = Subscription.Status.PAST_DUE
            sub.save(update_fields=["renewal_attempts", "last_renewal_error", "status",
                                    "updated_at"])
            _notify(sub.user, "Your plan couldn't renew",
                    f"We couldn't charge your card ({sub.last_renewal_error}). Update it in "
                    "Settings → Subscription within 3 days to keep your plan.")
            out["failed"] += 1
    lapsed = Subscription.objects.filter(
        provider=Subscription.Provider.PAYSTACK,
        status__in=[Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE],
        current_period_end__lte=now - RENEWAL_GRACE,
    ).exclude(tier="shadow")
    for sub in lapsed:
        sub.status = Subscription.Status.CANCELLED
        sub.save(update_fields=["status", "updated_at"])
        pause_excess_bots_for_tier(sub.user, "shadow")
        _notify(sub.user, "Your plan has ended",
                "You're on the free plan now. Bots over the free limits were paused, not "
                "deleted. Renew any time in Settings → Subscription.")
        out["lapsed"] += 1
    return out


def expire_listing_access() -> int:
    """Pause copies of monthly-rented listings whose rent ran out."""
    from bots.models import Bot
    from marketplace.models import ListingAccess

    now = timezone.now()
    n = 0
    for acc in ListingAccess.objects.filter(expires_at__lte=now).select_related("listing"):
        bots = list(Bot.objects.filter(owner=acc.user, source_listing=acc.listing,
                                       status=Bot.Status.RUNNING))
        for b in bots:
            b.status = Bot.Status.PAUSED
            b.last_error = "Paused: the monthly rent for this marketplace strategy ended."
            b.save(update_fields=["status", "last_error", "updated_at"])
            n += 1
        if bots:
            _notify(acc.user, "Strategy rent ended",
                    f"Copies of “{acc.listing.title}” are paused. Renew in the marketplace "
                    "to continue.")
    return n


def _notify(user, title: str, body: str) -> None:
    try:
        from notifications.models import Kind
        from notifications.services import notify

        notify(user, Kind.SYSTEM, title, body, dedupe_key=f"billing:{title}")
    except Exception:
        pass
