"""Paid marketplace listings: pricing, payout account, buy / rent, access, reviews."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from billing import payments as pay
from billing.models import Purchase
from bots.models import Bot
from marketplace.models import ListingAccess
from marketplace.tests.test_marketplace import client_for, seasoned_bot, user

D = Decimal


@pytest.fixture
def sandbox(settings):
    settings.PAYSTACK_SANDBOX = True
    settings.PAYSTACK_SECRET_KEY = ""
    return settings


@pytest.fixture
def creator(db):
    return user("seller@example.co.za", name="Thabo Seller")


@pytest.fixture
def buyer(db):
    return user("payer@example.co.za")


def payout(c):
    return c.post("/api/v1/marketplace/payout-account/", {
        "account_name": "Thabo Seller", "bank_code": "470010",
        "account_number": "1234567890"}, format="json")


def list_bot(c, bot, **kw):
    return c.post("/api/v1/marketplace/listings/", {
        "bot_id": str(bot.id), "title": "Paid trend", **kw}, format="json")


def pay_for(p_ref):
    p = Purchase.objects.get(reference=p_ref)
    return pay.confirm_purchase(p.reference, {"status": "success", "currency": "ZAR",
                                              "amount": int(p.amount_zar * 100)})


@pytest.mark.django_db
def test_paid_price_needs_payout_account(sandbox, creator):
    c = client_for(creator)
    r = list_bot(c, seasoned_bot(creator), price_type="one_off", price_zar="150")
    assert r.status_code == 400 and r.data["code"] == "payout_account_required"
    assert payout(c).data["account"]["account_last4"] == "7890"
    r = list_bot(c, seasoned_bot(creator), price_type="one_off", price_zar="150")
    assert r.status_code == 201, r.data
    assert r.data["price_type"] == "one_off" and r.data["commission_pct"] == "0.00"


@pytest.mark.django_db
@pytest.mark.parametrize("price", ["5", "20000", "abc"])
def test_price_limits(sandbox, creator, price):
    c = client_for(creator)
    payout(c)
    r = list_bot(c, seasoned_bot(creator), price_type="monthly", price_zar=price)
    assert r.status_code == 400 and r.data["code"] == "bad_price"


@pytest.mark.django_db
def test_buy_then_copy_one_off(sandbox, creator, buyer):
    cc, bc = client_for(creator), client_for(buyer)
    payout(cc)
    lid = list_bot(cc, seasoned_bot(creator), price_type="one_off", price_zar="150").data["id"]
    r = bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {}, format="json")
    assert r.status_code == 402 and r.data["code"] == "purchase_required"
    r = bc.post(f"/api/v1/marketplace/listings/{lid}/buy/", {}, format="json")
    assert r.status_code == 201 and r.data["amount_zar"] == "150.00"
    p = Purchase.objects.get(reference=r.data["reference"])
    assert p.subaccount.startswith("ACCT_") and p.platform_share_pct == D("20")
    pay_for(p.reference)
    assert bc.get(f"/api/v1/marketplace/listings/{lid}/").data["my_access"]["active"] is True
    assert bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {},
                   format="json").status_code == 201
    again = bc.post(f"/api/v1/marketplace/listings/{lid}/buy/", {}, format="json")
    assert again.data["code"] == "already_owned"
    # The creator's earnings show the sale (sandbox sales counted separately)
    e = cc.get("/api/v1/marketplace/earnings/").data["listings"][0]
    assert e["test_sales"] == 1 and e["price_type"] == "one_off"


@pytest.mark.django_db
def test_monthly_rent_extends_and_expiry_pauses_copies(sandbox, creator, buyer):
    cc, bc = client_for(creator), client_for(buyer)
    payout(cc)
    lid = list_bot(cc, seasoned_bot(creator), price_type="monthly", price_zar="99").data["id"]
    for _ in range(2):
        ref = bc.post(f"/api/v1/marketplace/listings/{lid}/buy/", {},
                      format="json").data["reference"]
        pay_for(ref)
    acc = ListingAccess.objects.get(user=buyer)
    assert (acc.expires_at - timezone.now()).days >= 59
    bot_id = bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {},
                     format="json").data["id"]
    Bot.objects.filter(id=bot_id).update(status=Bot.Status.RUNNING)
    acc.expires_at = timezone.now() - timedelta(minutes=1)
    acc.save()
    assert pay.expire_listing_access() == 1
    assert Bot.objects.get(id=bot_id).status == Bot.Status.PAUSED


@pytest.mark.django_db
def test_free_and_profit_share_unchanged(sandbox, creator, buyer):
    cc, bc = client_for(creator), client_for(buyer)
    lid = list_bot(cc, seasoned_bot(creator), price_type="free").data["id"]
    assert bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {},
                   format="json").status_code == 201
    r = list_bot(cc, seasoned_bot(creator), commission_pct="15")
    assert r.data["price_type"] == "profit_share" and r.data["commission_pct"] == "15.00"


@pytest.mark.django_db
def test_reviews_only_from_copiers(sandbox, creator, buyer):
    cc, bc = client_for(creator), client_for(buyer)
    lid = list_bot(cc, seasoned_bot(creator), price_type="free").data["id"]
    r = bc.post(f"/api/v1/marketplace/listings/{lid}/reviews/", {"rating": 5}, format="json")
    assert r.status_code == 403
    bc.post(f"/api/v1/marketplace/listings/{lid}/copy/", {}, format="json")
    assert bc.post(f"/api/v1/marketplace/listings/{lid}/reviews/", {"rating": 9},
                   format="json").status_code == 400
    r = bc.post(f"/api/v1/marketplace/listings/{lid}/reviews/",
                {"rating": 4, "comment": "Solid"}, format="json")
    assert r.status_code == 200 and r.data["reviews"][0]["rating"] == 4
    bc.post(f"/api/v1/marketplace/listings/{lid}/reviews/", {"rating": 5}, format="json")
    d = bc.get(f"/api/v1/marketplace/listings/{lid}/").data
    assert d["rating"] == {"average": 5.0, "count": 1}  # one review per person
    assert cc.post(f"/api/v1/marketplace/listings/{lid}/reviews/", {"rating": 5},
                   format="json").status_code == 403  # creator can't rate themselves
