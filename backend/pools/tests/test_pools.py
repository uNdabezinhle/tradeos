"""Community pools: unit accounting, fairness, fees, loss limit, votes."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db.models import Sum
from rest_framework.test import APIClient

from bots.models import Bot, EquitySnapshot, Position
from pools.models import Pool, PoolTransaction, Proposal
from pools.services import pool_equity, process_dealing
from wallet.models import LedgerEntry
from wallet.services import account_balance, ensure_cash_account, seed_cash

User = get_user_model()
D = Decimal


def person(email, cash="10000", name=""):
    from billing.models import get_or_create_subscription

    u = User.objects.create_user(email=email, password="SecurePass1234!", full_name=name)
    sub = get_or_create_subscription(u)
    sub.tier = "trader"
    sub.save()
    seed_cash(u, D(cash), reference=f"seed-{email}")
    return u


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def cash(u):
    return account_balance(ensure_cash_account(u))


def make_pool(manager, **kw):
    body = {"name": "Rynfield Traders", "kind": "society", "dealing": "instant",
            "min_contribution": "100", "performance_fee_pct": "0", "max_loss_pct": "20",
            "bot": {"venue": "paper", "symbol": "BTC/USDT", "preset": "trend_follower"}, **kw}
    r = api(manager).post("/api/v1/pools/", body, format="json")
    assert r.status_code == 201, r.data
    return Pool.objects.get(id=r.data["id"])


def gain(pool, amount):
    """Simulate trading P&L on the pool's bot."""
    pos, _ = Position.objects.get_or_create(bot=pool.bot, symbol=pool.bot.symbol)
    pos.realised_pnl += D(amount)
    pos.save()


def join(u, pool, amount, code=None):
    return api(u).post(f"/api/v1/pools/{pool.id}/contribute/",
                       {"amount": amount, "invite_code": code or pool.invite_code}, format="json")


@pytest.fixture
def people(db):
    return person("mgr@example.co.za", name="Ndaba Manager"), person("a@example.co.za"), \
        person("b@example.co.za")


def test_fair_units_for_late_joiners(people):
    mgr, a, _ = people
    pool = make_pool(mgr, initial_contribution="1000")
    pool.refresh_from_db()
    assert pool.units_outstanding == D("1000") and pool.nav_per_unit == D("1")
    gain(pool, "200")                      # pool now worth 1200 → NAV 1.2
    r = join(a, pool, "600")
    assert r.status_code == 200, r.data
    pool.refresh_from_db()
    assert pool.nav_per_unit == D("1.2")
    assert r.data["me"]["units"] == "500.00000000"   # 600 / 1.2
    assert r.data["me"]["share_pct"] == "33.33"
    # the earlier member keeps the whole 200 gain; the joiner starts even
    mgr_view = api(mgr).get(f"/api/v1/pools/{pool.id}/").data["me"]
    assert mgr_view["value"] == "1200.00" and mgr_view["profit"] == "200.00"
    assert r.data["me"]["profit"] == "0.00"
    gain(pool, "180")                      # +10% on 1800 equity, split by units
    process_dealing(pool)
    mgr_view = api(mgr).get(f"/api/v1/pools/{pool.id}/").data["me"]
    a_view = api(a).get(f"/api/v1/pools/{pool.id}/").data["me"]
    assert mgr_view["profit"] == "320.00" and a_view["profit"] == "60.00"


def test_withdrawal_pays_units_at_nav_and_ledger_balances(people):
    mgr, a, _ = people
    pool = make_pool(mgr, initial_contribution="1000")
    join(a, pool, "1000")
    gain(pool, "500")                      # NAV 1.25
    before = cash(a)
    r = api(a).post(f"/api/v1/pools/{pool.id}/withdraw/", {"units": "all"}, format="json")
    assert r.data["transaction_status"] == "settled"
    assert cash(a) - before == D("1250.00")
    pool.refresh_from_db()
    assert pool.units_outstanding == D("1000") and pool.nav_per_unit == D("1.25")
    assert pool_equity(pool) == D("1250")
    total = LedgerEntry.objects.aggregate(s=Sum("amount"))["s"]
    assert total == 0                      # double-entry: every movement balances


def test_performance_fee_only_above_high_water_mark(people):
    mgr, a, _ = people
    pool = make_pool(mgr, performance_fee_pct="20")
    join(a, pool, "1000")
    m0 = cash(mgr)
    gain(pool, "100")
    process_dealing(pool)                  # 20% of 100 gain = 20
    assert cash(mgr) - m0 == D("20.00")
    pool.refresh_from_db()
    assert pool.hwm_nav_per_unit == D("1.08")
    gain(pool, "-50")
    process_dealing(pool)                  # below the mark: no fee
    gain(pool, "30")
    process_dealing(pool)                  # back to 1.06, still below 1.08: no fee
    assert cash(mgr) - m0 == D("20.00")
    assert pool.transactions.filter(kind=PoolTransaction.Kind.FEE).count() == 1


def test_society_needs_invite_public_does_not(people):
    mgr, a, b = people
    society = make_pool(mgr)
    r = api(a).post(f"/api/v1/pools/{society.id}/contribute/", {"amount": "200"}, format="json")
    assert r.status_code == 404           # can't even see it without the code
    r = api(a).post(f"/api/v1/pools/{society.id}/contribute/",
                    {"amount": "200", "invite_code": "wrong"}, format="json")
    assert r.status_code == 404
    assert join(a, society, "200").status_code == 200
    public = make_pool(mgr, name="Open Pool", kind="public")
    r = api(b).post(f"/api/v1/pools/{public.id}/contribute/", {"amount": "200"}, format="json")
    assert r.status_code == 200, r.data
    listed = api(b).get("/api/v1/pools/").data["results"]
    assert {p["name"] for p in listed} == {"Open Pool"}
    assert "invite_code" not in listed[0]


@pytest.mark.parametrize("amount,code", [("50", "below_minimum"), ("99999", "insufficient_cash")])
def test_contribution_rules(people, amount, code):
    mgr, a, _ = people
    pool = make_pool(mgr)
    r = join(a, pool, amount)
    assert r.status_code == 400 and r.data["code"] == code


def test_daily_dealing_holds_money_until_dealing_and_can_cancel(people):
    mgr, a, _ = people
    pool = make_pool(mgr, dealing="daily")
    before = cash(a)
    r = join(a, pool, "500")
    assert r.data["transaction_status"] == "pending" and cash(a) == before - 500
    tx = r.data["me"]["pending"][0]["id"]
    api(a).post(f"/api/v1/pools/{pool.id}/cancel/", {"transaction_id": tx}, format="json")
    assert cash(a) == before
    join(a, pool, "500")
    r = api(mgr).post(f"/api/v1/pools/{pool.id}/deal/")
    assert r.data["dealing_result"]["contributions"] == 1
    assert api(a).post(f"/api/v1/pools/{pool.id}/deal/").status_code == 403


def test_withdrawal_waits_while_capital_is_in_a_position(people):
    mgr, a, _ = people
    pool = make_pool(mgr, initial_contribution="1000")
    Position.objects.create(bot=pool.bot, symbol="BTC/USDT", quantity=D("0.01"),
                            average_entry=D("90000"))  # 900 tied up
    EquitySnapshot.objects.create(bot=pool.bot, equity=D("1000"), mark_price=D("90000"),
                                  taken_at=pool.created_at)
    r = api(mgr).post(f"/api/v1/pools/{pool.id}/withdraw/", {"units": "500"}, format="json")
    assert r.data["transaction_status"] == "pending"
    assert "Waiting" in r.data["me"]["pending"][0]["note"]


def test_loss_limit_pauses_and_asks_members_to_vote(people):
    mgr, a, _ = people
    pool = make_pool(mgr, max_loss_pct="10", initial_contribution="1000")
    Bot.objects.filter(pk=pool.bot_id).update(status=Bot.Status.RUNNING)
    gain(pool, "-150")
    process_dealing(pool)
    pool.refresh_from_db()
    assert pool.status == Pool.Status.PAUSED
    assert Bot.objects.get(pk=pool.bot_id).status == Bot.Status.PAUSED
    prop = pool.proposals.get(kind=Proposal.Kind.RESUME)
    assert "Loss limit hit" in prop.reason
    # Members' money stays withdrawable while paused
    r = api(mgr).post(f"/api/v1/pools/{pool.id}/withdraw/", {"units": "100"}, format="json")
    assert r.status_code == 200


def test_votes_are_weighted_by_units(people):
    mgr, a, b = people
    pool = make_pool(mgr, initial_contribution="300")
    join(a, pool, "500")
    join(b, pool, "200")                   # mgr 30%, a 50%, b 20%
    r = api(b).post(f"/api/v1/pools/{pool.id}/proposals/",
                    {"kind": "change_risk", "payload": {"stop_loss_pct": "3"},
                     "reason": "tighter stop"}, format="json")
    assert r.status_code == 201, r.data
    prop = r.data["proposals"][0]
    assert prop["status"] == "open" and prop["tally"]["yes_pct"] == "20.00"
    r = api(mgr).post(f"/api/v1/pools/{pool.id}/proposals/{prop['id']}/vote/",
                      {"approve": True}, format="json")
    assert r.data["proposals"][0]["status"] == "open"   # 50% is not a majority
    r = api(a).post(f"/api/v1/pools/{pool.id}/proposals/{prop['id']}/vote/",
                    {"approve": True}, format="json")
    assert r.data["proposals"][0]["status"] == "passed"
    assert Bot.objects.get(pk=pool.bot_id).stop_loss_pct == D("3")


def test_majority_no_rejects(people):
    mgr, a, _ = people
    pool = make_pool(mgr, initial_contribution="300")
    join(a, pool, "700")
    api(mgr).post(f"/api/v1/pools/{pool.id}/proposals/",
                  {"kind": "change_fee", "payload": {"performance_fee_pct": "25"}}, format="json")
    prop = Proposal.objects.get(pool=pool)
    r = api(a).post(f"/api/v1/pools/{pool.id}/proposals/{prop.id}/vote/",
                    {"approve": False}, format="json")
    assert r.data["proposals"][0]["status"] == "rejected"
    pool.refresh_from_db()
    assert pool.performance_fee_pct == D("0")


def test_pool_bot_is_locked_and_cannot_go_live(people, settings):
    mgr, _, _ = people
    pool = make_pool(mgr, initial_contribution="1000")
    c = api(mgr)
    r = c.patch(f"/api/v1/bots/{pool.bot_id}/", {"stop_loss_pct": "1"}, format="json")
    assert r.status_code == 400
    r = c.post("/api/v1/wallet/allocate/", {"bot_id": str(pool.bot_id), "amount": "10"},
               format="json")
    assert r.status_code == 400
    settings.LIVE_TRADING_ENABLED = True
    g = c.get(f"/api/v1/bots/{pool.bot_id}/graduation/").data
    assert any("community pool" in b for b in g.get("blockers", [])) or not g["eligible"]


def test_wind_up_pays_everyone_out(people):
    mgr, a, _ = people
    pool = make_pool(mgr, initial_contribution="1000")
    join(a, pool, "1000")
    gain(pool, "200")
    m0, a0 = cash(mgr), cash(a)
    api(mgr).post(f"/api/v1/pools/{pool.id}/proposals/", {"kind": "wind_up"}, format="json")
    prop = Proposal.objects.get(pool=pool)
    api(a).post(f"/api/v1/pools/{pool.id}/proposals/{prop.id}/vote/", {"approve": True},
                format="json")
    pool.refresh_from_db()
    assert pool.status == Pool.Status.WOUND_UP and pool.units_outstanding == 0
    assert cash(mgr) - m0 == D("1100.00") and cash(a) - a0 == D("1100.00")
