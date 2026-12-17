"""Billing jobs: subscription renewals / lapses and marketplace rent expiry."""

from __future__ import annotations

from celery import shared_task


@shared_task
def billing_daily():
    from billing.payments import expire_listing_access, renew_due_subscriptions

    out = renew_due_subscriptions()
    out["listing_copies_paused"] = expire_listing_access()
    return out
