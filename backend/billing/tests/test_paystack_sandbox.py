"""Paystack mock/sandbox checkout + verify E2E (no network)."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from billing.models import Invoice, Subscription, get_or_create_subscription

User = get_user_model()


@pytest.mark.django_db
def test_paystack_mock_checkout_and_verify(settings):
    settings.DEBUG = True
    settings.BILLING_ENABLED = False
    settings.PAYSTACK_SECRET_KEY = ""
    settings.PAYSTACK_SANDBOX = False

    user = User.objects.create_user(
        email="ps@example.co.za", password="SecurePass1234!"
    )
    get_or_create_subscription(user)
    client = APIClient()
    client.force_authenticate(user=user)

    checkout = client.post(
        "/api/v1/billing/subscription/checkout/",
        {
            "tier": "trader",
            "provider": "paystack",
            "interval": "monthly",
            "mock": True,
        },
        format="json",
    )
    assert checkout.status_code == 200, checkout.data
    assert checkout.data["status"] == "checkout_ready"
    assert checkout.data.get("mock") is True
    assert "authorization_url" in checkout.data
    ref = checkout.data["reference"]

    verify = client.post(
        "/api/v1/billing/subscription/paystack/verify/",
        {"reference": ref, "mock": True},
        format="json",
    )
    assert verify.status_code == 200, verify.data
    assert verify.data["ok"] is True
    assert verify.data["tier"] == "trader"

    sub = Subscription.objects.get(user=user)
    assert sub.tier == "trader"
    assert Invoice.objects.filter(user=user, reference=ref).exists()


@pytest.mark.django_db
def test_demo_status_endpoint():
    client = APIClient()
    resp = client.get("/api/v1/ops/demo-status/")
    assert resp.status_code == 200
    assert "partner_checklist" in resp.data
    assert "warnings" in resp.data
