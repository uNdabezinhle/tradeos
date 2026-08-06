"""Payment provider clients — Paystack (ZAR) and Stripe (intl)."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from django.conf import settings

logger = logging.getLogger("billing")


def paystack_secret() -> str:
    return getattr(settings, "PAYSTACK_SECRET_KEY", "") or ""


def paystack_is_test_key(secret: str | None = None) -> bool:
    s = secret if secret is not None else paystack_secret()
    return s.startswith("sk_test_")


def paystack_sandbox_allowed() -> bool:
    """True when we may call Paystack test API without full BILLING_ENABLED."""
    if getattr(settings, "PAYSTACK_SANDBOX", False):
        return True
    return paystack_is_test_key()


def paystack_initialize(
    *,
    email: str,
    amount_kobo: int,
    reference: str,
    metadata: dict[str, Any],
    callback_url: str = "",
    mock: bool = False,
) -> dict[str, Any]:
    secret = paystack_secret()
    if mock or (not secret and (settings.DEBUG or getattr(settings, "TESTING", False))):
        # Deterministic sandbox mock for local E2E without network
        return {
            "status": True,
            "message": "mock_initialize",
            "data": {
                "authorization_url": (
                    f"https://checkout.paystack.com/mock/{reference}"
                ),
                "access_code": f"mock_{reference[:12]}",
                "reference": reference,
            },
        }
    if not secret:
        return {
            "status": False,
            "message": "PAYSTACK_SECRET_KEY not configured",
            "data": {},
        }
    payload = {
        "email": email,
        "amount": amount_kobo,
        "reference": reference,
        "currency": "ZAR",
        "metadata": metadata,
    }
    if callback_url:
        payload["callback_url"] = callback_url
    try:
        resp = httpx.post(
            "https://api.paystack.co/transaction/initialize",
            json=payload,
            headers={"Authorization": f"Bearer {secret}"},
            timeout=20.0,
        )
        return resp.json()
    except Exception as exc:
        logger.exception("Paystack init failed")
        return {"status": False, "message": str(exc)[:200], "data": {}}


def paystack_verify(reference: str, *, mock: bool = False) -> dict[str, Any]:
    secret = paystack_secret()
    if mock or (not secret and (settings.DEBUG or getattr(settings, "TESTING", False))):
        return {
            "status": True,
            "data": {
                "status": "success",
                "reference": reference,
                "amount": 29900,
                "currency": "ZAR",
                "metadata": {},
            },
        }
    if not secret:
        return {"status": False, "message": "PAYSTACK_SECRET_KEY not configured"}
    try:
        resp = httpx.get(
            f"https://api.paystack.co/transaction/verify/{reference}",
            headers={"Authorization": f"Bearer {secret}"},
            timeout=20.0,
        )
        return resp.json()
    except Exception as exc:
        logger.exception("Paystack verify failed")
        return {"status": False, "message": str(exc)[:200]}


def stripe_create_checkout_session(
    *,
    customer_email: str,
    amount_cents: int,
    reference: str,
    success_url: str,
    cancel_url: str,
    metadata: dict[str, str],
) -> dict[str, Any]:
    secret = getattr(settings, "STRIPE_SECRET_KEY", "") or ""
    if not secret:
        return {"error": "STRIPE_SECRET_KEY not configured"}
    data = {
        "mode": "payment",
        "success_url": success_url or "https://tradeos.co.za/billing/success",
        "cancel_url": cancel_url or "https://tradeos.co.za/billing/cancel",
        "customer_email": customer_email,
        "client_reference_id": reference,
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][product_data][name]": f"TRADΞOS {metadata.get('tier', 'plan')}",
        "line_items[0][price_data][unit_amount]": str(amount_cents),
        "line_items[0][quantity]": "1",
    }
    for k, v in metadata.items():
        data[f"metadata[{k}]"] = v
    try:
        resp = httpx.post(
            "https://api.stripe.com/v1/checkout/sessions",
            data=data,
            auth=(secret, ""),
            timeout=20.0,
        )
        return resp.json()
    except Exception as exc:
        logger.exception("Stripe session failed")
        return {"error": str(exc)[:200]}
