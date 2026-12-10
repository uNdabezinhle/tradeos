"""Commission settlement: wallet ledger payouts, shortfalls, overdue blocks, waivers."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from bots.models import Bot
from marketplace.models import CommissionCharge
from marketplace.services import (
    MarketplaceError,
    platform_revenue_account,
    settle_all,
    settle_charge,
    waive_charge,
)
from marketplace.tasks import settle_commissions
from marketplace.tests.test_marketplace import client_for, publish, seasoned_bot, user
from wallet.models import LedgerEntry
from wallet.services import account_balance, ensure_cash_account, seed_cash

D = Decimal


@pytest.fixture
def setup(db):
    creator = user("creator@example.co.za", name="Ndaba")
    buyer = user("buyer@example.co.za")
    lid = publish(client_for(creator), seasoned_bot(creator)).data["id"]
    copy = client_for(buyer).post(f"/api/v1/marketplace/listings/{lid}/copy/", {},
                                  format="json").data["id"]
    bot = Bot.objects.get(id=copy)
    return creator, buyer, bot


def charge(bot, commission, *, age_days=0):
    commission = D(commission)
    fee = commission * D("0.2")
    ch = CommissionCharge.objects.create(
        listing=bot.source_listing, creator_id=bot.source_listing.owner_id,
        subscriber_id=bot.owner_id, bot=bot, profit_base=commission * 5, rate_pct=D("20"),
        commission=commission, platform_fee=fee, creator_amount=commission - fee,
    )
    if age_days:
        CommissionCharge.objects.filter(pk=ch.pk).update(
            created_at=timezone.now() - timedelta(days=age_days))
        ch.refresh_from_db()
    return ch


def cash(u):
    return account_balance(ensure_cash_account(u))


def test_settle_moves_money_through_the_ledger(setup):
    creator, buyer, bot = setup
    seed_cash(buyer, D("100"), reference="top-up")
    before_buyer, before_creator = cash(buyer), cash(creator)
    ch = charge(bot, "10")
    assert settle_charge(ch) is True
    ch.refresh_from_db()
    assert ch.status == CommissionCharge.Status.SETTLED and ch.settled_at is not None
    assert cash(buyer) == before_buyer - D("10")
    assert cash(creator) == before_creator + D("8")
    assert account_balance(platform_revenue_account()) == D("2")
    # Settling again is a no-op (idempotent).
    assert settle_charge(ch) is True
    assert cash(buyer) == before_buyer - D("10")
    from django.db.models import Sum
    assert LedgerEntry.objects.aggregate(s=Sum("amount"))["s"] == 0


def test_shortfall_leaves_charge_accrued_and_queue_ordered(setup):
    creator, buyer, bot = setup
    drain = cash(buyer)
    old = charge(bot, "5", age_days=2)
    new = charge(bot, "1")
    # Wallet holds whatever was left after the copy's allocation; make it short.
    if drain >= 5:
        from wallet.models import LedgerTransaction
        from wallet.services import get_external_account, post
        post(kind=LedgerTransaction.Kind.ADJUSTMENT, reference="drain",
             legs=[(ensure_cash_account(buyer), -(drain - D("3"))),
                   (get_external_account(), drain - D("3"))])
    r = client_for(buyer).post("/api/v1/marketplace/settle/")
    assert r.status_code == 402
    assert r.data["settled"] == 0 and r.data["outstanding_count"] == 2
    old.refresh_from_db()
    new.refresh_from_db()
    # The newer, affordable charge does not jump ahead of the older one.
    assert old.status == new.status == CommissionCharge.Status.ACCRUED
    assert old.attempts == 1 and "below" in old.last_failure
    seed_cash(buyer, D("10"), reference="top-up-2")
    r = client_for(buyer).post("/api/v1/marketplace/settle/")
    assert r.status_code == 200 and r.data["settled"] == 2 and r.data["outstanding"] == "0"


def test_overdue_blocks_new_copies_and_promotion(setup, settings):
    creator, buyer, bot = setup
    settings.MARKETPLACE_GRACE_DAYS = 7
    from wallet.models import LedgerTransaction
    from wallet.services import get_external_account, post
    bal = cash(buyer)
    if bal > 0:
        post(kind=LedgerTransaction.Kind.ADJUSTMENT, reference="empty",
             legs=[(ensure_cash_account(buyer), -bal), (get_external_account(), bal)])
    charge(bot, "4", age_days=10)
    lid = str(bot.source_listing_id)
    r = client_for(buyer).post(f"/api/v1/marketplace/listings/{lid}/copy/", {}, format="json")
    assert r.status_code >= 400 and r.data["code"] == "commission_overdue"
    m = client_for(buyer).get("/api/v1/marketplace/my-copies/").data
    assert m["overdue"] is True and m["total_owed"] == "4.00" and len(m["unpaid"]) == 1
    from bots.views import BotViewSet
    blockers = BotViewSet()._promotion_blockers(buyer, bot)
    assert any("overdue" in b for b in blockers)


def test_periodic_task_settles_everyone_it_can(setup):
    creator, buyer, bot = setup
    seed_cash(buyer, D("50"), reference="top-up")
    charge(bot, "3")
    charge(bot, "2")
    out = settle_commissions()
    assert out["settled"] == 2 and out["short"] == 0
    assert settle_all()["settled"] == 0
    e = client_for(creator).get("/api/v1/marketplace/earnings/").data
    assert e["total_settled"] == "4.00" and e["total_accrued"] == "0.00"


def test_creator_can_waive_unpaid_only(setup):
    creator, buyer, bot = setup
    ch = charge(bot, "6")
    r = client_for(buyer).post(f"/api/v1/marketplace/charges/{ch.id}/waive/")
    assert r.status_code == 404
    with pytest.raises(MarketplaceError):
        waive_charge(ch, buyer)
    r = client_for(creator).post(f"/api/v1/marketplace/charges/{ch.id}/waive/")
    assert r.status_code == 200 and r.data["status"] == "waived"
    r = client_for(creator).post(f"/api/v1/marketplace/charges/{ch.id}/waive/")
    assert r.status_code == 409
    seed_cash(buyer, D("50"), reference="top-up")
    assert settle_charge(ch) is False  # waived charges are never collected
