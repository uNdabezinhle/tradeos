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
    subaccount: str = "",
) -> dict[str, Any]:
    """Open a checkout. ``subaccount`` splits the payment: Paystack settles the
    creator's part straight to them and keeps the main account's share."""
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
    if subaccount:
        payload["subaccount"] = subaccount
        payload["bearer"] = "subaccount"  # Paystack's fee comes out of the creator's part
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


# ------------------------------------------------------------------ transfers
def _paystack_mock_allowed() -> bool:
    return not paystack_secret() and (settings.DEBUG or getattr(settings, "TESTING", False))


def _paystack_call(method: str, path: str, **kwargs) -> dict[str, Any]:
    secret = paystack_secret()
    if not secret:
        return {"status": False, "message": "PAYSTACK_SECRET_KEY not configured", "data": {}}
    try:
        resp = httpx.request(
            method, f"https://api.paystack.co{path}",
            headers={"Authorization": f"Bearer {secret}"}, timeout=20.0, **kwargs,
        )
        return resp.json()
    except Exception as exc:
        logger.exception("Paystack %s %s failed", method, path)
        return {"status": False, "message": str(exc)[:200], "data": {}}


def paystack_list_banks() -> dict[str, Any]:
    """South African banks that accept Paystack transfers."""
    if _paystack_mock_allowed():
        return {"status": True, "data": [
            {"name": "Mock Bank", "code": "MOCK", "type": "basa"},
            {"name": "Capitec Bank", "code": "470010", "type": "basa"},
        ]}
    return _paystack_call("GET", "/bank", params={"country": "south africa", "currency": "ZAR"})


def paystack_create_recipient(*, name: str, account_number: str, bank_code: str) -> dict[str, Any]:
    """Register a bank account for transfers. The full account number goes to
    Paystack only; callers keep the returned recipient_code."""
    if _paystack_mock_allowed():
        return {"status": True, "data": {
            "recipient_code": f"RCP_mock{account_number[-4:]}",
            "details": {"bank_name": "Mock Bank", "account_name": name},
        }}
    return _paystack_call("POST", "/transferrecipient", json={
        "type": "basa", "name": name, "account_number": account_number,
        "bank_code": bank_code, "currency": "ZAR",
    })


def paystack_transfer(*, amount_cents: int, recipient_code: str, reference: str,
                      reason: str) -> dict[str, Any]:
    """Send a ZAR transfer. Paystack reports the final result by webhook
    (transfer.success / transfer.failed / transfer.reversed)."""
    if _paystack_mock_allowed():
        return {"status": True, "data": {
            "transfer_code": f"TRF_mock_{reference[-8:]}", "status": "pending",
            "reference": reference,
        }}
    return _paystack_call("POST", "/transfer", json={
        "source": "balance", "amount": amount_cents, "recipient": recipient_code,
        "reference": reference, "reason": reason[:100], "currency": "ZAR",
    })


def paystack_charge_authorization(*, email: str, amount_kobo: int, authorization_code: str,
                                  reference: str, metadata: dict[str, Any]) -> dict[str, Any]:
    """Charge a saved card again (subscription renewal)."""
    if _paystack_mock_allowed():
        return {"status": True, "data": {"status": "success", "reference": reference,
                                         "amount": amount_kobo, "currency": "ZAR",
                                         "metadata": metadata}}
    return _paystack_call("POST", "/transaction/charge_authorization", json={
        "email": email, "amount": amount_kobo, "authorization_code": authorization_code,
        "reference": reference, "currency": "ZAR", "metadata": metadata,
    })


def paystack_create_subaccount(*, business_name: str, bank_code: str, account_number: str,
                               platform_share_pct: float) -> dict[str, Any]:
    """Creator payout account. ``percentage_charge`` is the share the main
    (TRADΞOS) account keeps from each sale."""
    if _paystack_mock_allowed():
        return {"status": True, "data": {
            "subaccount_code": f"ACCT_mock{account_number[-4:]}",
            "settlement_bank": "Mock Bank", "account_number": account_number,
        }}
    return _paystack_call("POST", "/subaccount", json={
        "business_name": business_name[:100], "settlement_bank": bank_code,
        "account_number": account_number, "percentage_charge": platform_share_pct,
        "currency": "ZAR",
    })

