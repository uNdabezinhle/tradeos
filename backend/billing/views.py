"""Subscription API + payment provider webhooks (Paystack ZAR, Stripe intl)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid

from django.conf import settings
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ControlAuditLog
from billing.enforcement import pause_excess_bots_for_tier
from billing.models import (
    BillingEvent,
    Subscription,
    effective_tier_key,
    get_or_create_subscription,
)
from billing.tiers import TIERS, get_tier, tier_to_dict

logger = logging.getLogger("billing")


def payments_mode() -> str:
    from billing.payments import mode

    return mode()


class TierListView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        return Response([tier_to_dict(t) for t in TIERS.values()])


class SubscriptionView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        sub = get_or_create_subscription(request.user)
        tier = get_tier(sub.tier)
        return Response(
            {
                "tier": sub.tier,
                "status": sub.status,
                "provider": sub.provider,
                "current_period_end": sub.current_period_end,
                "cancel_at_period_end": sub.cancel_at_period_end,
                "billing_interval": sub.billing_interval,
                "effective_tier": effective_tier_key(request.user),
                "auto_renew": bool(sub.paystack_authorization_code)
                and not sub.cancel_at_period_end,
                "card": ({"last4": sub.card_last4, "brand": sub.card_brand}
                         if sub.card_last4 else None),
                "last_renewal_error": sub.last_renewal_error,
                "payments_mode": payments_mode(),
                "limits": tier_to_dict(tier),
                "live_trading_platform_enabled": getattr(
                    settings, "LIVE_TRADING_ENABLED", False
                ),
                "billing_enabled": getattr(settings, "BILLING_ENABLED", False),
                "disclaimer": (
                    "Subscription software only. No performance fees. "
                    "TRADΞOS does not guarantee returns."
                ),
            }
        )


class CheckoutView(APIView):
    """
    Start a subscription checkout.

    When BILLING_ENABLED is False (default until legal review), returns a
    dry-run payload so clients can integrate without charging real money.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        tier_key = (request.data.get("tier") or "").lower()
        if tier_key not in TIERS or tier_key == "shadow":
            return Response(
                {"detail": "Choose trader, pro, or desk."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        provider = (request.data.get("provider") or "paystack").lower()
        if provider not in ("paystack", "stripe"):
            return Response(
                {"detail": "provider must be paystack or stripe."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tier = get_tier(tier_key)
        sub = get_or_create_subscription(request.user)

        from billing.providers import (
            paystack_initialize,
            paystack_sandbox_allowed,
            stripe_create_checkout_session,
        )

        billing_on = getattr(settings, "BILLING_ENABLED", False)
        sandbox = paystack_sandbox_allowed() and provider == "paystack"
        use_mock = bool(request.data.get("mock")) or (
            settings.DEBUG and not getattr(settings, "PAYSTACK_SECRET_KEY", "")
        )
        # Local partner demos: mock Paystack checkout without secrets
        debug_mock = (
            settings.DEBUG
            and provider == "paystack"
            and (use_mock or request.data.get("mock") is True)
        )

        # Prefer explicit dry-run activate over mock checkout
        if (
            not billing_on
            and request.data.get("dry_run_activate")
            and settings.DEBUG
        ):
            old = sub.tier
            sub.tier = tier_key
            sub.status = Subscription.Status.ACTIVE
            sub.provider = Subscription.Provider.MANUAL
            sub.save()
            ControlAuditLog.objects.create(
                user=request.user,
                action="subscription.dry_run_activate",
                detail={"from": old, "to": tier_key},
            )
            return Response(
                {
                    "status": "activated_dry_run",
                    "tier": tier_key,
                    "disclaimer": "DEBUG dry-run only. No payment processed.",
                }
            )

        if not billing_on and not sandbox and not debug_mock:
            return Response(
                {
                    "status": "billing_disabled",
                    "detail": (
                        "Billing is disabled until legal review completes "
                        "(doc 10). Set PAYSTACK_SANDBOX=True + sk_test_ key for "
                        "sandbox checkout, or dry_run_activate / mock in DEBUG."
                    ),
                    "tier_requested": tier_key,
                    "provider": provider,
                    "amount_zar": tier.price_zar_monthly if provider == "paystack" else None,
                    "amount_usd": tier.price_usd_monthly if provider == "stripe" else None,
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not billing_on and sandbox and not settings.DEBUG and not use_mock:
            # Production process must not use sandbox without DEBUG unless explicitly flagged
            if not getattr(settings, "PAYSTACK_SANDBOX", False):
                return Response(
                    {"detail": "Sandbox checkout only when PAYSTACK_SANDBOX=True."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        interval = (request.data.get("interval") or "monthly").lower()
        if interval not in ("monthly", "annual"):
            return Response(
                {"detail": "interval must be monthly or annual."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Annual = 10 months price (2 months free)
        if interval == "annual":
            amount_zar = tier.price_zar_monthly * 10
            amount_usd = tier.price_usd_monthly * 10
        else:
            amount_zar = tier.price_zar_monthly
            amount_usd = tier.price_usd_monthly

        reference = f"tos_{request.user.id.hex[:8]}_{uuid.uuid4().hex[:12]}"
        meta = {
            "user_id": str(request.user.id),
            "tier": tier_key,
            "interval": interval,
        }
        BillingEvent.objects.create(
            user=request.user,
            provider=provider,
            event_type="checkout.created",
            external_id=reference,
            payload={**meta, "sandbox": sandbox or use_mock or debug_mock},
        )

        if provider == "paystack":
            init = paystack_initialize(
                email=request.user.email,
                amount_kobo=amount_zar * 100,
                reference=reference,
                metadata=meta,
                callback_url=request.data.get("callback_url", ""),
                mock=use_mock or debug_mock,
            )
            data = init.get("data") or {}
            return Response(
                {
                    "status": "checkout_ready" if init.get("status") else "error",
                    "provider": "paystack",
                    "sandbox": sandbox or use_mock or debug_mock,
                    "mock": use_mock or debug_mock,
                    "reference": reference,
                    "amount_kobo": amount_zar * 100,
                    "currency": "ZAR",
                    "interval": interval,
                    "public_key": getattr(settings, "PAYSTACK_PUBLIC_KEY", ""),
                    "authorization_url": data.get("authorization_url"),
                    "access_code": data.get("access_code"),
                    "email": request.user.email,
                    "provider_message": init.get("message"),
                    "disclaimer": (
                        "Sandbox/test mode — no production charges unless "
                        "BILLING_ENABLED and live keys after legal review."
                    ),
                }
            )

        session = stripe_create_checkout_session(
            customer_email=request.user.email,
            amount_cents=amount_usd * 100,
            reference=reference,
            success_url=request.data.get("success_url", ""),
            cancel_url=request.data.get("cancel_url", ""),
            metadata={k: str(v) for k, v in meta.items()},
        )
        return Response(
            {
                "status": "checkout_ready" if session.get("id") else "error",
                "provider": "stripe",
                "reference": reference,
                "amount_cents": amount_usd * 100,
                "currency": "USD",
                "interval": interval,
                "publishable_key": getattr(settings, "STRIPE_PUBLISHABLE_KEY", ""),
                "checkout_url": session.get("url"),
                "session_id": session.get("id"),
                "provider_error": session.get("error"),
            }
        )


class CancelSubscriptionView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        sub = get_or_create_subscription(request.user)
        sub.cancel_at_period_end = True
        sub.save(update_fields=["cancel_at_period_end", "updated_at"])
        # Immediate downgrade to shadow for dry-run simplicity unless period end set
        if not sub.current_period_end or settings.DEBUG:
            sub.tier = "shadow"
            sub.status = Subscription.Status.CANCELLED
            sub.save(update_fields=["tier", "status", "updated_at"])
            paused = pause_excess_bots_for_tier(request.user, "shadow")
        else:
            paused = 0
        ControlAuditLog.objects.create(
            user=request.user,
            action="subscription.cancel",
            detail={"paused_bots": paused},
        )
        return Response(
            {
                "status": sub.status,
                "tier": sub.tier,
                "bots_paused": paused,
                "detail": "Cancelled. Excess bots paused, not deleted (FR-083).",
            }
        )


class PaystackWebhookView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    def post(self, request):
        secret = getattr(settings, "PAYSTACK_SECRET_KEY", "")
        signature = request.headers.get("X-Paystack-Signature", "")
        raw = request.body
        if secret and signature:
            expected = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
            if not hmac.compare_digest(expected, signature):
                return Response({"detail": "Invalid signature"}, status=400)
        elif not settings.DEBUG:
            return Response({"detail": "Webhook not configured"}, status=503)

        try:
            payload = json.loads(raw.decode() or "{}")
        except json.JSONDecodeError:
            return Response({"detail": "Bad JSON"}, status=400)

        event = payload.get("event", "unknown")
        data = payload.get("data") or {}
        reference = data.get("reference", "")
        BillingEvent.objects.create(
            provider="paystack",
            event_type=event,
            external_id=reference,
            payload=payload if isinstance(payload, dict) else {},
        )

        meta_any = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        if event == "charge.success" and (
            str(meta_any.get("purpose", "")).startswith("purchase:")
            or str(reference).startswith("pur_")
        ):
            from billing.payments import confirm_purchase

            confirm_purchase(reference, data)
            return Response({"ok": True})
        if event == "charge.success" and (
            meta_any.get("purpose") == "wallet_deposit" or str(reference).startswith("dep_")
        ):
            from wallet.funding import confirm_deposit

            confirm_deposit(reference, data)
            return Response({"ok": True})
        if event.startswith("transfer."):
            from wallet.funding import handle_transfer_event

            handle_transfer_event(event, data)
            return Response({"ok": True})

        if event == "charge.success":
            from billing.services import activate_paid_subscription
            from billing.tiers import get_tier

            meta = data.get("metadata") or {}
            # Only activate when the amount matches the plan that was quoted
            tier_key = meta.get("tier", "trader")
            months = 10 if meta.get("interval") == "annual" else 1
            expected = get_tier(tier_key).price_zar_monthly * months * 100
            if (int(data.get("amount") or 0) < expected
                    or str(data.get("currency", "ZAR")).upper() != "ZAR"):
                return Response({"ok": True, "ignored": "amount_mismatch"})
            activate_paid_subscription(
                authorization=data.get("authorization") if isinstance(
                    data.get("authorization"), dict) else None,
                user_id=meta.get("user_id"),
                tier=meta.get("tier", "trader"),
                provider=Subscription.Provider.PAYSTACK,
                reference=reference,
                amount=data.get("amount"),  # kobo
                currency="ZAR",
                interval=meta.get("interval", "monthly"),
            )

        return Response({"ok": True})


class StripeWebhookView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    def post(self, request):
        # Signature verification requires stripe SDK; stub records event in DEBUG
        secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")
        if not secret and not settings.DEBUG:
            return Response({"detail": "Webhook not configured"}, status=503)

        try:
            payload = json.loads(request.body.decode() or "{}")
        except json.JSONDecodeError:
            return Response({"detail": "Bad JSON"}, status=400)

        event_type = payload.get("type", "unknown")
        event_id = payload.get("id", "")
        BillingEvent.objects.create(
            provider="stripe",
            event_type=event_type,
            external_id=event_id,
            payload=payload if isinstance(payload, dict) else {},
        )
        if event_type == "checkout.session.completed":
            from billing.services import activate_paid_subscription

            obj = payload.get("data", {}).get("object", {})
            meta = obj.get("metadata") or {}
            activate_paid_subscription(
                user_id=meta.get("user_id"),
                tier=meta.get("tier", "trader"),
                provider=Subscription.Provider.STRIPE,
                reference=obj.get("client_reference_id") or event_id,
                amount=obj.get("amount_total"),  # cents
                currency=(obj.get("currency") or "usd").upper(),
                interval=meta.get("interval", "monthly"),
            )
        return Response({"ok": True})


class InvoiceListView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from billing.models import Invoice

        rows = Invoice.objects.filter(user=request.user)[:50]
        return Response(
            [
                {
                    "id": str(i.id),
                    "tier": i.tier,
                    "provider": i.provider,
                    "amount": str(i.amount),
                    "currency": i.currency,
                    "reference": i.reference,
                    "created_at": i.created_at.isoformat(),
                }
                for i in rows
            ]
        )


class PaystackVerifyView(APIView):
    """
    Verify a Paystack transaction after redirect (sandbox or production).

    POST {"reference": "...", "mock": true}  # mock only in DEBUG/tests
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from billing.providers import paystack_verify
        from billing.services import activate_paid_subscription

        reference = request.data.get("reference", "")
        if not reference:
            return Response(
                {"detail": "reference is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        use_mock = bool(request.data.get("mock")) and (
            settings.DEBUG or getattr(settings, "TESTING", False)
        )
        result = paystack_verify(reference, mock=use_mock)
        data = result.get("data") or {}
        if not result.get("status") or data.get("status") != "success":
            return Response(
                {
                    "ok": False,
                    "detail": result.get("message") or "Payment not successful",
                    "provider": result,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        meta = data.get("metadata") or {}
        # Prefer checkout-created event payload for tier/user
        from billing.models import BillingEvent

        ev = BillingEvent.objects.filter(
            provider="paystack", external_id=reference
        ).first()
        if ev and isinstance(ev.payload, dict):
            meta = {**meta, **ev.payload}

        tier = meta.get("tier", "trader")
        interval = meta.get("interval", "monthly")
        user_id = meta.get("user_id") or str(request.user.id)
        if str(user_id) != str(request.user.id) and not request.user.is_staff:
            return Response(
                {"detail": "Reference does not belong to this user."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not use_mock:
            months = 10 if interval == "annual" else 1
            expected = get_tier(tier).price_zar_monthly * months * 100
            if (int(data.get("amount") or 0) < expected
                    or str(data.get("currency") or "ZAR").upper() != "ZAR"):
                return Response(
                    {"detail": "The amount paid doesn't match this plan.",
                     "code": "amount_mismatch"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        activate_paid_subscription(
            user_id=user_id,
            tier=tier,
            provider=Subscription.Provider.PAYSTACK,
            reference=reference,
            amount=data.get("amount"),
            currency=data.get("currency") or "ZAR",
            interval=interval,
            authorization=data.get("authorization") if isinstance(
                data.get("authorization"), dict) else None,
        )
        ControlAuditLog.objects.create(
            user=request.user,
            action="subscription.paystack_verified",
            detail={"reference": reference, "tier": tier, "mock": use_mock},
        )
        sub = get_or_create_subscription(request.user)
        return Response(
            {
                "ok": True,
                "tier": sub.tier,
                "status": sub.status,
                "reference": reference,
                "mock": use_mock,
                "disclaimer": "Subscription software only. No performance fees. No guaranteed returns.",
            }
        )
