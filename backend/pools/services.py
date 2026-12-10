"""Pool rules: contributions and withdrawals at NAV, fees, loss limit, votes.

Money moves through the wallet ledger (demo cash today):

* contribution request: member cash → pool escrow (held until dealing)
* dealing: escrow → pool trading account at NAV/unit (units issued)
* withdrawal at dealing: pool trading account → member cash (units cancelled)
* trading P&L is booked into the ledger at each dealing (mark-to-market) so
  the pool's account always equals its equity.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from bots.models import Bot, EquitySnapshot, Position
from pools.models import Pool, PoolMember, PoolNav, PoolTransaction, Proposal, Vote
from wallet.models import Account, LedgerTransaction
from wallet.services import (
    account_balance,
    ensure_bot_account,
    ensure_cash_account,
    get_external_account,
    post,
)

ZERO = Decimal("0")
UNIT_Q = Decimal("0.00000001")
CASH_Q = Decimal("0.01")


class PoolError(Exception):
    def __init__(self, message: str, code: str = "pool_error"):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ helpers
def _escrow(pool: Pool) -> Account:
    acct, _ = Account.objects.get_or_create(
        owner=None, type=Account.Type.BOT_ALLOCATION, asset="USDT",
        label=f"pool-escrow:{pool.id}",
    )
    return acct


def _trading(pool: Pool) -> Account:
    return ensure_bot_account(pool.manager, pool.bot_id)


def _ref(kind: str, pool: Pool) -> str:
    return f"pool:{kind}:{pool.id}:{uuid.uuid4()}"


def _position(bot: Bot) -> Position | None:
    return Position.objects.filter(bot=bot, symbol=bot.symbol).first()


def pool_equity(pool: Pool) -> Decimal:
    """Allocation + realised + unrealised at the latest known price."""
    bot = Bot.objects.get(pk=pool.bot_id)
    pos = _position(bot)
    realised = pos.realised_pnl if pos else ZERO
    unrealised = ZERO
    if pos and pos.quantity != 0 and pos.average_entry > 0:
        snap = EquitySnapshot.objects.filter(bot=bot, mark_price__isnull=False) \
            .order_by("-taken_at").first()
        mark = snap.mark_price if snap else pos.average_entry
        unrealised = (mark - pos.average_entry) * pos.quantity
    return (bot.allocation or ZERO) + realised + unrealised


def free_cash(pool: Pool, equity: Decimal) -> Decimal:
    """Equity not tied up as margin in open positions (what can be paid out now)."""
    bot = pool.bot
    pos = _position(bot)
    if not pos or pos.quantity == 0:
        return equity
    lev = max(bot.leverage or Decimal("1"), Decimal("1"))
    return equity - abs(pos.quantity) * pos.average_entry / lev


def _move_bot_capital(bot: Bot, delta: Decimal) -> None:
    """Capital in/out of the pool bot. The peak moves with it so a withdrawal
    isn't mistaken for a trading drawdown by the risk manager."""
    bot.allocation = (bot.allocation or ZERO) + delta
    if bot.peak_equity:
        bot.peak_equity = max(ZERO, bot.peak_equity + delta)
    bot.save(update_fields=["allocation", "peak_equity", "updated_at"])


def _next_dealing(pool: Pool, now):
    if pool.dealing == Pool.Dealing.WEEKLY:
        return now + timedelta(days=7)
    if pool.dealing == Pool.Dealing.DAILY:
        return now + timedelta(days=1)
    return None


def member_of(pool: Pool, user) -> PoolMember | None:
    return PoolMember.objects.filter(pool=pool, user=user).first()


# ------------------------------------------------------------------ setup
def create_pool(manager, bot: Bot, *, name: str, description: str = "", kind: str = "society",
                min_contribution="50", max_members=50, performance_fee_pct="0",
                max_loss_pct="20", dealing="daily", vote_threshold_pct="50") -> Pool:
    if bot.owner_id != manager.id:
        raise PoolError("The pool's bot must be yours.", "not_owner")
    if hasattr(bot, "listing") or bot.source_listing_id:
        raise PoolError("Marketplace bots can't be used for a pool.", "marketplace_bot")
    if bot.execution_mode == Bot.ExecutionMode.LIVE:
        raise PoolError("Pools start on demo money; use a demo bot.", "live_bot")
    if (bot.allocation or ZERO) != 0:
        raise PoolError("Use a new bot with no allocation; the pool funds it.", "bot_funded")
    if kind not in Pool.Kind.values:
        raise PoolError("Kind must be society or public.", "bad_kind")
    if dealing not in Pool.Dealing.values:
        raise PoolError("Dealing must be instant, daily or weekly.", "bad_dealing")
    fee = Decimal(str(performance_fee_pct))
    cap = Decimal(str(getattr(settings, "POOLS_MAX_PERFORMANCE_FEE_PCT", "30")))
    if not ZERO <= fee <= cap:
        raise PoolError(f"Performance fee must be 0–{cap}%.", "bad_fee")
    loss = Decimal(str(max_loss_pct))
    if not Decimal("1") <= loss <= Decimal("90"):
        raise PoolError("Loss limit must be 1–90%.", "bad_loss_limit")
    threshold = Decimal(str(vote_threshold_pct))
    if not Decimal("50") <= threshold <= Decimal("100"):
        raise PoolError("Vote threshold must be 50–100%.", "bad_threshold")
    name = (name or "").strip()
    if len(name) < 3:
        raise PoolError("Name must be 3–80 characters.", "bad_name")
    with transaction.atomic():
        pool = Pool.objects.create(
            name=name[:80], description=(description or "")[:2000], kind=kind, manager=manager,
            bot=bot, min_contribution=Decimal(str(min_contribution)),
            max_members=int(max_members), performance_fee_pct=fee, max_loss_pct=loss,
            dealing=dealing, vote_threshold_pct=threshold,
        )
        PoolMember.objects.create(pool=pool, user=manager, role=PoolMember.Role.MANAGER)
        pool.next_dealing_at = _next_dealing(pool, timezone.now())
        pool.save(update_fields=["next_dealing_at"])
    return pool


# ------------------------------------------------------------------ requests
def request_contribution(pool: Pool, user, amount, invite_code: str | None = None) -> PoolTransaction:
    amount = Decimal(str(amount)).quantize(CASH_Q)
    if pool.status != Pool.Status.OPEN:
        raise PoolError("This pool isn't taking contributions right now.", "pool_not_open")
    member = member_of(pool, user)
    if member is None:
        if pool.kind == Pool.Kind.SOCIETY and invite_code != pool.invite_code:
            raise PoolError("This society is invite-only; ask the manager for the invite code.",
                            "invite_required")
        if pool.members.count() >= pool.max_members:
            raise PoolError("This pool is full.", "pool_full")
    if amount < pool.min_contribution:
        raise PoolError(f"Minimum contribution is {pool.min_contribution}.", "below_minimum")
    cash = ensure_cash_account(user)
    if amount > account_balance(cash):
        raise PoolError("Not enough cash in your wallet.", "insufficient_cash")
    with transaction.atomic():
        if member is None:
            member = PoolMember.objects.create(pool=pool, user=user)
        post(kind=LedgerTransaction.Kind.ALLOCATION, reference=_ref("escrow", pool),
             legs=[(cash, -amount), (_escrow(pool), amount)],
             memo=f"Contribution to pool {pool.name} (held until dealing)")
        tx = PoolTransaction.objects.create(pool=pool, member=member,
                                            kind=PoolTransaction.Kind.CONTRIBUTE, amount=amount)
    if pool.dealing == Pool.Dealing.INSTANT:
        process_dealing(pool)
        tx.refresh_from_db()
    return tx


def request_withdrawal(pool: Pool, user, units=None) -> PoolTransaction:
    member = member_of(pool, user)
    if member is None:
        raise PoolError("You're not a member of this pool.", "not_member")
    pending = sum((t.units for t in member.transactions.filter(
        kind=PoolTransaction.Kind.WITHDRAW, status=PoolTransaction.Status.PENDING)), ZERO)
    available = member.units - pending
    units = available if units in (None, "", "all") else Decimal(str(units)).quantize(UNIT_Q)
    if units <= 0 or units > available:
        raise PoolError(f"You can withdraw up to {available} units.", "bad_units")
    tx = PoolTransaction.objects.create(pool=pool, member=member,
                                        kind=PoolTransaction.Kind.WITHDRAW, units=units)
    if pool.dealing == Pool.Dealing.INSTANT:
        process_dealing(pool)
        tx.refresh_from_db()
    return tx


def cancel_request(pool: Pool, user, tx_id) -> PoolTransaction:
    member = member_of(pool, user)
    tx = PoolTransaction.objects.filter(pool=pool, member=member, id=tx_id,
                                        status=PoolTransaction.Status.PENDING).first()
    if tx is None:
        raise PoolError("No pending request with that id.", "not_found")
    with transaction.atomic():
        if tx.kind == PoolTransaction.Kind.CONTRIBUTE:
            post(kind=LedgerTransaction.Kind.DEALLOCATION, reference=_ref("refund", pool),
                 legs=[(_escrow(pool), -tx.amount), (ensure_cash_account(user), tx.amount)],
                 memo=f"Cancelled contribution to pool {pool.name}")
        tx.status = PoolTransaction.Status.CANCELLED
        tx.settled_at = timezone.now()
        tx.save(update_fields=["status", "settled_at"])
    return tx


# ------------------------------------------------------------------ dealing
def process_dealing(pool: Pool) -> dict:
    """Price the pool, take the fee, settle withdrawals then contributions."""
    with transaction.atomic():
        pool = Pool.objects.select_for_update().get(pk=pool.pk)
        bot = Bot.objects.select_for_update().get(pk=pool.bot_id)
        pool.bot = bot
        now = timezone.now()
        trading = _trading(pool)

        equity = pool_equity(pool)
        # Book trading P&L so the ledger account equals the pool's equity.
        drift = (equity - account_balance(trading)).quantize(UNIT_Q)
        if drift:
            post(kind=LedgerTransaction.Kind.ADJUSTMENT, reference=_ref("pnl", pool),
                 legs=[(get_external_account(), -drift), (trading, drift)],
                 memo=f"Pool {pool.name}: trading P&L to {equity:.2f}")

        units = pool.units_outstanding
        nav = (equity / units).quantize(UNIT_Q) if units > 0 else pool.nav_per_unit
        summary = {"nav_before_fee": str(nav), "fee": "0", "withdrawals": 0,
                   "contributions": 0, "deferred": 0}

        # Performance fee: share of gains above the high-water mark, in cash to the manager.
        if units > 0 and pool.performance_fee_pct > 0 and nav > pool.hwm_nav_per_unit:
            fee = ((nav - pool.hwm_nav_per_unit) * units * pool.performance_fee_pct / 100) \
                .quantize(CASH_Q, rounding=ROUND_DOWN)
            if fee > 0:
                post(kind=LedgerTransaction.Kind.FEE, reference=_ref("fee", pool),
                     legs=[(trading, -fee), (ensure_cash_account(pool.manager), fee)],
                     memo=f"Pool {pool.name}: manager performance fee")
                _move_bot_capital(bot, -fee)
                equity -= fee
                nav = (equity / units).quantize(UNIT_Q)
                PoolTransaction.objects.create(
                    pool=pool, kind=PoolTransaction.Kind.FEE, status=PoolTransaction.Status.SETTLED,
                    amount=fee, nav_per_unit=nav, settled_at=now,
                    member=member_of(pool, pool.manager),
                    note=f"{pool.performance_fee_pct}% of gains above {pool.hwm_nav_per_unit}")
                summary["fee"] = str(fee)
        if units > 0:
            pool.hwm_nav_per_unit = max(pool.hwm_nav_per_unit, nav)

        # Withdrawals first (at today's price), limited to cash not held as margin.
        for tx in pool.transactions.filter(kind=PoolTransaction.Kind.WITHDRAW,
                                           status=PoolTransaction.Status.PENDING) \
                .select_related("member"):
            payout = (tx.units * nav).quantize(CASH_Q, rounding=ROUND_DOWN)
            if payout > free_cash(pool, equity):
                tx.note = "Waiting for open positions to close"
                tx.save(update_fields=["note"])
                summary["deferred"] += 1
                continue
            member = tx.member
            post(kind=LedgerTransaction.Kind.DEALLOCATION, reference=_ref("withdraw", pool),
                 legs=[(trading, -payout), (ensure_cash_account(member.user), payout)],
                 memo=f"Withdrawal from pool {pool.name}")
            _move_bot_capital(bot, -payout)
            equity -= payout
            member.units -= tx.units
            member.withdrawn += payout
            member.save(update_fields=["units", "withdrawn"])
            pool.units_outstanding -= tx.units
            tx.amount, tx.nav_per_unit = payout, nav
            tx.status, tx.settled_at, tx.note = PoolTransaction.Status.SETTLED, now, ""
            tx.save(update_fields=["amount", "nav_per_unit", "status", "settled_at", "note"])
            summary["withdrawals"] += 1

        # Contributions buy units at the same price.
        for tx in pool.transactions.filter(kind=PoolTransaction.Kind.CONTRIBUTE,
                                           status=PoolTransaction.Status.PENDING) \
                .select_related("member"):
            new_units = (tx.amount / nav).quantize(UNIT_Q, rounding=ROUND_DOWN)
            post(kind=LedgerTransaction.Kind.ALLOCATION, reference=_ref("invest", pool),
                 legs=[(_escrow(pool), -tx.amount), (trading, tx.amount)],
                 memo=f"Contribution invested in pool {pool.name}")
            _move_bot_capital(bot, tx.amount)
            equity += tx.amount
            member = tx.member
            member.units += new_units
            member.contributed += tx.amount
            member.save(update_fields=["units", "contributed"])
            pool.units_outstanding += new_units
            tx.units, tx.nav_per_unit = new_units, nav
            tx.status, tx.settled_at = PoolTransaction.Status.SETTLED, now
            tx.save(update_fields=["units", "nav_per_unit", "status", "settled_at"])
            summary["contributions"] += 1

        if pool.units_outstanding > 0:
            pool.nav_per_unit = (equity / pool.units_outstanding).quantize(UNIT_Q)
        pool.peak_nav_per_unit = max(pool.peak_nav_per_unit, pool.nav_per_unit)
        pool.last_dealing_at = now
        pool.next_dealing_at = _next_dealing(pool, now)
        pool.save()
        PoolNav.objects.create(pool=pool, equity=equity, units=pool.units_outstanding,
                               nav_per_unit=pool.nav_per_unit)
        summary.update(nav=str(pool.nav_per_unit), equity=str(equity.quantize(CASH_Q)),
                       units=str(pool.units_outstanding))
    check_loss_limit(pool)
    return summary


def check_loss_limit(pool: Pool) -> bool:
    """Pause trading if value per unit falls max_loss_pct below its peak, and
    ask members to vote on resuming."""
    pool.refresh_from_db()
    if pool.status not in (Pool.Status.OPEN, Pool.Status.CLOSED) or pool.units_outstanding <= 0:
        return False
    equity = pool_equity(pool)
    nav = equity / pool.units_outstanding
    floor = pool.peak_nav_per_unit * (1 - pool.max_loss_pct / 100)
    if nav > floor:
        return False
    with transaction.atomic():
        pool.status = Pool.Status.PAUSED
        pool.save(update_fields=["status", "updated_at"])
        Bot.objects.filter(pk=pool.bot_id).update(status=Bot.Status.PAUSED)
        manager = member_of(pool, pool.manager)
        if not pool.proposals.filter(kind=Proposal.Kind.RESUME, status=Proposal.Status.OPEN).exists():
            Proposal.objects.create(
                pool=pool, proposer=manager, kind=Proposal.Kind.RESUME,
                reason=f"Loss limit hit: value per unit {nav:.4f} is more than "
                       f"{pool.max_loss_pct}% below its peak {pool.peak_nav_per_unit:.4f}.",
                expires_at=timezone.now() + timedelta(days=_vote_days()),
            )
    return True


# ------------------------------------------------------------------ governance
def _vote_days() -> int:
    return int(getattr(settings, "POOLS_VOTE_DAYS", 3))


RISK_FIELDS = {"stop_loss_pct", "take_profit_pct", "max_position_pct", "max_drawdown_pct",
               "max_hold_minutes"}


def _validate_payload(pool: Pool, kind: str, payload: dict) -> dict:
    from bots.strategies import get_strategy

    if kind == Proposal.Kind.CHANGE_STRATEGY:
        key = payload.get("strategy_key", pool.bot.strategy_key)
        try:
            params = get_strategy(key).validate_params(payload.get("strategy_params") or {})
        except ValueError as exc:
            raise PoolError(str(exc), "bad_strategy") from exc
        out = {"strategy_key": key, "strategy_params": params}
        if payload.get("interval"):
            from brokers.markets import ALLOWED_INTERVALS

            if payload["interval"] not in ALLOWED_INTERVALS:
                raise PoolError("Unknown interval.", "bad_interval")
            out["interval"] = payload["interval"]
        return out
    if kind == Proposal.Kind.CHANGE_RISK:
        out = {}
        for k, v in payload.items():
            if k not in RISK_FIELDS:
                raise PoolError(f"Can't vote on '{k}'.", "bad_field")
            if v is not None and not (ZERO < Decimal(str(v)) <= Decimal("1440")):
                raise PoolError(f"Invalid value for {k}.", "bad_value")
            out[k] = None if v is None else str(v)
        if not out:
            raise PoolError("Nothing to change.", "empty")
        return out
    if kind == Proposal.Kind.CHANGE_FEE:
        fee = Decimal(str(payload.get("performance_fee_pct", "-1")))
        cap = Decimal(str(getattr(settings, "POOLS_MAX_PERFORMANCE_FEE_PCT", "30")))
        if not ZERO <= fee <= cap:
            raise PoolError(f"Fee must be 0–{cap}%.", "bad_fee")
        return {"performance_fee_pct": str(fee)}
    return {}


def propose(pool: Pool, user, kind: str, payload: dict | None = None, reason: str = "") -> Proposal:
    member = member_of(pool, user)
    if member is None or (member.units <= 0 and member.role != PoolMember.Role.MANAGER):
        raise PoolError("Only members holding units can propose.", "not_member")
    if kind not in Proposal.Kind.values:
        raise PoolError("Unknown proposal type.", "bad_kind")
    if pool.proposals.filter(kind=kind, status=Proposal.Status.OPEN).exists():
        raise PoolError("There's already an open vote of this type.", "duplicate")
    clean = _validate_payload(pool, kind, payload or {})
    prop = Proposal.objects.create(pool=pool, proposer=member, kind=kind, payload=clean,
                                   reason=(reason or "")[:500],
                                   expires_at=timezone.now() + timedelta(days=_vote_days()))
    if member.units > 0:
        cast_vote(prop, user, True)
        prop.refresh_from_db()
    return prop


def tally(prop: Proposal) -> dict:
    total = prop.pool.units_outstanding
    yes = sum((v.member.units for v in prop.votes.select_related("member") if v.approve), ZERO)
    no = sum((v.member.units for v in prop.votes.select_related("member") if not v.approve), ZERO)

    def pct(x: Decimal) -> Decimal:
        return (x / total * 100).quantize(CASH_Q) if total > 0 else ZERO

    return {"yes_pct": str(pct(yes)), "no_pct": str(pct(no)),
            "threshold_pct": str(prop.pool.vote_threshold_pct), "voters": prop.votes.count()}


def cast_vote(prop: Proposal, user, approve: bool) -> Proposal:
    if prop.status != Proposal.Status.OPEN:
        raise PoolError("This vote is closed.", "closed")
    member = member_of(prop.pool, user)
    if member is None or member.units <= 0:
        raise PoolError("Only members holding units can vote.", "not_member")
    Vote.objects.update_or_create(proposal=prop, member=member, defaults={"approve": approve})
    _decide(prop)
    return prop


def _decide(prop: Proposal) -> None:
    """Units are votes. Passes once 'yes' is MORE than the threshold share of
    all units (a 50% threshold means a strict majority; 100% means everyone);
    fails once 'yes' can no longer get there."""
    t = tally(prop)
    threshold = Decimal(t["threshold_pct"])
    yes, no = Decimal(t["yes_pct"]), Decimal(t["no_pct"])
    unanimous = threshold >= 100
    passed = yes >= 100 if unanimous else yes > threshold
    lost = no > 0 if unanimous else (Decimal("100") - no) <= threshold
    if passed:
        prop.status, prop.decided_at = Proposal.Status.PASSED, timezone.now()
        prop.save(update_fields=["status", "decided_at"])
        execute(prop)
    elif lost:
        prop.status, prop.decided_at = Proposal.Status.REJECTED, timezone.now()
        prop.save(update_fields=["status", "decided_at"])


def execute(prop: Proposal) -> None:
    pool = prop.pool
    bot = pool.bot
    if prop.kind == Proposal.Kind.PAUSE:
        bot.status = Bot.Status.PAUSED
        bot.save(update_fields=["status", "updated_at"])
        pool.status = Pool.Status.PAUSED
    elif prop.kind == Proposal.Kind.RESUME:
        if bot.allocation and bot.allocation > 0:
            bot.status = Bot.Status.RUNNING
            bot.save(update_fields=["status", "updated_at"])
        pool.status = Pool.Status.OPEN
        pool.peak_nav_per_unit = pool.nav_per_unit  # restart the loss limit from here
    elif prop.kind in (Proposal.Kind.CHANGE_STRATEGY, Proposal.Kind.CHANGE_RISK):
        for k, v in prop.payload.items():
            if k == "max_hold_minutes":
                v = int(Decimal(v)) if v is not None else None
            elif k in RISK_FIELDS and v is not None:
                v = Decimal(v)
            setattr(bot, k, v)
        bot.save()
    elif prop.kind == Proposal.Kind.CHANGE_FEE:
        pool.performance_fee_pct = Decimal(prop.payload["performance_fee_pct"])
    elif prop.kind == Proposal.Kind.WIND_UP:
        wind_up(pool)
        return
    pool.save()


def wind_up(pool: Pool) -> dict:
    """Close every position and pay every member out at the final value."""
    from bots.engine import liquidate_bot_sync

    pos = _position(pool.bot)
    if pos and pos.quantity != 0:
        liquidate_bot_sync(pool.bot_id)
    Bot.objects.filter(pk=pool.bot_id).update(status=Bot.Status.STOPPED)
    for m in pool.members.filter(units__gt=0):
        if not m.transactions.filter(kind=PoolTransaction.Kind.WITHDRAW,
                                     status=PoolTransaction.Status.PENDING).exists():
            PoolTransaction.objects.create(pool=pool, member=m,
                                           kind=PoolTransaction.Kind.WITHDRAW, units=m.units,
                                           note="Wind-up")
    for tx in pool.transactions.filter(kind=PoolTransaction.Kind.CONTRIBUTE,
                                       status=PoolTransaction.Status.PENDING):
        cancel_request(pool, tx.member.user, tx.id)
    summary = process_dealing(pool)
    Pool.objects.filter(pk=pool.pk).update(status=Pool.Status.WOUND_UP)
    return summary


def expire_votes() -> int:
    n = 0
    for prop in Proposal.objects.filter(status=Proposal.Status.OPEN,
                                        expires_at__lte=timezone.now()):
        prop.status, prop.decided_at = Proposal.Status.EXPIRED, timezone.now()
        prop.save(update_fields=["status", "decided_at"])
        n += 1
    return n
