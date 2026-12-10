"""Community pools API."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import ControlAuditLog
from bots.models import Bot
from marketplace.serializers import creator_name
from pools.models import Pool, PoolMember, PoolTransaction, Proposal
from pools.services import (
    PoolError,
    cancel_request,
    cast_vote,
    create_pool,
    member_of,
    pool_equity,
    process_dealing,
    propose,
    request_contribution,
    request_withdrawal,
    tally,
)

DISCLAIMER = (
    "Pools run on demo money. Pooling other people's money for real trading is "
    "regulated (in South Africa: CISCA / FSCA) and stays switched off until approved. "
    "Past results don't guarantee future profit."
)
Q2 = Decimal("0.01")


def _err(exc: PoolError, code=status.HTTP_400_BAD_REQUEST):
    return Response({"detail": str(exc), "code": exc.code}, status=code)


def _d(x, q=Q2):
    return str(Decimal(x).quantize(q))


def _audit(user, pool, action, detail=None):
    ControlAuditLog.objects.create(user=user, bot_id=pool.bot_id, action=f"pool.{action}",
                                   detail={"pool_id": str(pool.id), **(detail or {})})


def serialize_pool(pool: Pool, user, full: bool) -> dict:
    from bots.strategies import get_strategy

    me = member_of(pool, user)
    equity = pool_equity(pool)
    units = pool.units_outstanding
    live_nav = (equity / units) if units > 0 else pool.nav_per_unit
    bot = pool.bot
    data = {
        "id": str(pool.id), "name": pool.name, "description": pool.description,
        "kind": pool.kind, "status": pool.status, "dealing": pool.dealing,
        "manager": creator_name(pool.manager), "is_manager": pool.manager_id == user.id,
        "members_count": pool.members.count(), "max_members": pool.max_members,
        "min_contribution": _d(pool.min_contribution),
        "performance_fee_pct": _d(pool.performance_fee_pct),
        "max_loss_pct": _d(pool.max_loss_pct), "vote_threshold_pct": _d(pool.vote_threshold_pct),
        "equity": _d(equity), "units_outstanding": str(units),
        "nav_per_unit": _d(pool.nav_per_unit, Decimal("0.0001")),
        "live_nav_per_unit": _d(live_nav, Decimal("0.0001")),
        "return_since_start_pct": _d((live_nav - 1) * 100),
        "last_dealing_at": pool.last_dealing_at, "next_dealing_at": pool.next_dealing_at,
        "real_money": pool.real_money,
        "bot": {
            "id": str(bot.id) if pool.manager_id == user.id else None,
            "strategy_name": get_strategy(bot.strategy_key).display_name,
            "venue": bot.venue, "symbol": bot.symbol, "interval": bot.interval,
            "status": bot.status, "allow_short": bot.allow_short,
            "stop_loss_pct": str(bot.stop_loss_pct) if bot.stop_loss_pct is not None else None,
            "take_profit_pct": str(bot.take_profit_pct) if bot.take_profit_pct is not None else None,
        },
        "disclaimer": DISCLAIMER,
    }
    if me is not None:
        value = me.units * live_nav
        data["me"] = {
            "role": me.role, "units": str(me.units), "value": _d(value),
            "share_pct": _d(me.units / units * 100) if units > 0 else "0.00",
            "contributed": _d(me.contributed), "withdrawn": _d(me.withdrawn),
            "profit": _d(value + me.withdrawn - me.contributed),
            "pending": [
                {"id": str(t.id), "kind": t.kind, "amount": str(t.amount), "units": str(t.units),
                 "note": t.note}
                for t in me.transactions.filter(status=PoolTransaction.Status.PENDING)
            ],
        }
    if pool.manager_id == user.id:
        data["invite_code"] = pool.invite_code
    if full and (me is not None or pool.kind == Pool.Kind.PUBLIC):
        data["bot"]["strategy_params"] = bot.strategy_params if me is not None else None
        data["nav_history"] = [
            {"t": n.taken_at, "nav": _d(n.nav_per_unit, Decimal("0.0001")), "equity": _d(n.equity)}
            for n in pool.nav_history.order_by("-taken_at")[:200]
        ][::-1]
        data["members"] = [
            {"name": creator_name(m.user), "role": m.role,
             "share_pct": _d(m.units / units * 100) if units > 0 else "0.00"}
            for m in pool.members.select_related("user").order_by("-units")
        ] if me is not None else None
        data["proposals"] = [
            {"id": str(p.id), "kind": p.kind, "payload": p.payload, "reason": p.reason,
             "status": p.status, "expires_at": p.expires_at, "tally": tally(p),
             "proposer": creator_name(p.proposer.user),
             "my_vote": (lambda v: None if v is None else v.approve)(
                 p.votes.filter(member=me).first() if me else None)}
            for p in pool.proposals.all()[:20]
        ] if me is not None else None
    return data


def _visible_pool(request, pk) -> Pool:
    pool = get_object_or_404(Pool.objects.select_related("bot", "manager"), pk=pk)
    if pool.kind == Pool.Kind.SOCIETY and member_of(pool, request.user) is None \
            and request.query_params.get("invite") != pool.invite_code \
            and request.data.get("invite_code") != pool.invite_code:
        from django.http import Http404

        raise Http404
    return pool


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def pools(request):
    if request.method == "GET":
        qs = Pool.objects.select_related("bot", "manager")
        if request.query_params.get("mine") in ("1", "true"):
            qs = qs.filter(members__user=request.user)
        else:
            qs = qs.filter(Q(kind=Pool.Kind.PUBLIC) | Q(members__user=request.user)) \
                .exclude(Q(status=Pool.Status.WOUND_UP) & ~Q(members__user=request.user))
        return Response({"results": [serialize_pool(p, request.user, False) for p in qs.distinct()],
                         "disclaimer": DISCLAIMER})

    # Create: a fresh demo bot (from a preset or explicit settings) funded only by the pool.
    from bots.serializers import BotSerializer

    bot_fields = {k: v for k, v in (request.data.get("bot") or {}).items()}
    bot_fields.setdefault("name", f"Pool · {request.data.get('name', '')}"[:128])
    bot_fields["execution_mode"] = Bot.ExecutionMode.SHADOW
    ser = BotSerializer(data=bot_fields, context={"request": request})
    if not ser.is_valid():
        return Response({"bot": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
    bot = ser.save()
    try:
        pool = create_pool(
            request.user, bot,
            name=request.data.get("name", ""), description=request.data.get("description", ""),
            kind=request.data.get("kind", "society"),
            min_contribution=request.data.get("min_contribution", "50"),
            max_members=request.data.get("max_members", 50),
            performance_fee_pct=request.data.get("performance_fee_pct", "0"),
            max_loss_pct=request.data.get("max_loss_pct", "20"),
            dealing=request.data.get("dealing", "daily"),
            vote_threshold_pct=request.data.get("vote_threshold_pct", "50"),
        )
    except (PoolError, InvalidOperation, ValueError) as exc:
        bot.delete()
        if isinstance(exc, PoolError):
            return _err(exc)
        return Response({"detail": "Invalid number in pool settings."}, status=400)
    _audit(request.user, pool, "create", {"kind": pool.kind})
    initial = request.data.get("initial_contribution")
    if initial not in (None, "", "0"):
        try:
            request_contribution(pool, request.user, initial)
        except PoolError as exc:
            return Response({**serialize_pool(pool, request.user, True),
                             "warning": str(exc)}, status=status.HTTP_201_CREATED)
    pool.refresh_from_db()
    return Response(serialize_pool(pool, request.user, True), status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def pool_detail(request, pk):
    pool = _visible_pool(request, pk)
    if request.method == "PATCH":
        if pool.manager_id != request.user.id:
            return Response({"detail": "Only the manager can edit the pool."}, status=403)
        changed = []
        if "description" in request.data:
            pool.description = str(request.data["description"])[:2000]
            changed.append("description")
        if "status" in request.data:
            if request.data["status"] not in (Pool.Status.OPEN, Pool.Status.CLOSED) \
                    or pool.status in (Pool.Status.PAUSED, Pool.Status.WOUND_UP):
                return Response({"detail": "Manager can switch between open and closed only; "
                                           "resuming a paused pool needs a members' vote."},
                                status=400)
            pool.status = request.data["status"]
            changed.append("status")
        if "max_members" in request.data:
            n = int(request.data["max_members"])
            if n < pool.members.count():
                return Response({"detail": "Below the current member count."}, status=400)
            pool.max_members = n
            changed.append("max_members")
        if changed:
            pool.save(update_fields=[*changed, "updated_at"])
            _audit(request.user, pool, "update", {"fields": changed})
    return Response(serialize_pool(pool, request.user, True))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def join_preview(request, code):
    pool = get_object_or_404(Pool, invite_code=code)
    return Response(serialize_pool(pool, request.user, False))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def contribute(request, pk):
    pool = _visible_pool(request, pk)
    try:
        tx = request_contribution(pool, request.user, request.data.get("amount", "0"),
                                  request.data.get("invite_code"))
    except (InvalidOperation, ValueError):
        return Response({"detail": "Invalid amount."}, status=400)
    except PoolError as exc:
        return _err(exc)
    _audit(request.user, pool, "contribute", {"amount": str(tx.amount)})
    pool.refresh_from_db()
    return Response({"transaction_status": tx.status, **serialize_pool(pool, request.user, True)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def withdraw(request, pk):
    pool = _visible_pool(request, pk)
    try:
        tx = request_withdrawal(pool, request.user, request.data.get("units", "all"))
    except (InvalidOperation, ValueError):
        return Response({"detail": "Invalid units."}, status=400)
    except PoolError as exc:
        return _err(exc)
    _audit(request.user, pool, "withdraw", {"units": str(tx.units)})
    pool.refresh_from_db()
    return Response({"transaction_status": tx.status, **serialize_pool(pool, request.user, True)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def cancel(request, pk):
    pool = _visible_pool(request, pk)
    try:
        cancel_request(pool, request.user, request.data.get("transaction_id"))
    except PoolError as exc:
        return _err(exc)
    return Response(serialize_pool(pool, request.user, True))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def deal_now(request, pk):
    pool = _visible_pool(request, pk)
    if pool.manager_id != request.user.id:
        return Response({"detail": "Only the manager can run a dealing early."}, status=403)
    summary = process_dealing(pool)
    _audit(request.user, pool, "deal", summary)
    pool.refresh_from_db()
    return Response({**serialize_pool(pool, request.user, True), "dealing_result": summary})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def pause(request, pk):
    """Manager's emergency brake: pause trading now. Resuming needs a vote."""
    pool = _visible_pool(request, pk)
    if pool.manager_id != request.user.id:
        return Response({"detail": "Members pause through a vote."}, status=403)
    Bot.objects.filter(pk=pool.bot_id).update(status=Bot.Status.PAUSED)
    pool.status = Pool.Status.PAUSED
    pool.save(update_fields=["status", "updated_at"])
    _audit(request.user, pool, "pause")
    return Response(serialize_pool(pool, request.user, True))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def transactions(request, pk):
    pool = _visible_pool(request, pk)
    if member_of(pool, request.user) is None:
        return Response({"detail": "Members only."}, status=403)
    rows = [
        {"id": str(t.id), "kind": t.kind, "status": t.status, "amount": str(t.amount),
         "units": str(t.units), "nav_per_unit": str(t.nav_per_unit) if t.nav_per_unit else None,
         "member": creator_name(t.member.user) if t.member else None, "note": t.note,
         "requested_at": t.requested_at, "settled_at": t.settled_at}
        for t in pool.transactions.select_related("member__user").order_by("-requested_at")[:500]
    ]
    return Response({"transactions": rows})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def proposals(request, pk):
    pool = _visible_pool(request, pk)
    try:
        prop = propose(pool, request.user, request.data.get("kind", ""),
                       request.data.get("payload") or {}, request.data.get("reason", ""))
    except PoolError as exc:
        return _err(exc)
    _audit(request.user, pool, "propose", {"kind": prop.kind})
    pool.refresh_from_db()
    return Response(serialize_pool(pool, request.user, True), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def vote(request, pk, proposal_id):
    pool = _visible_pool(request, pk)
    prop = get_object_or_404(Proposal, pk=proposal_id, pool=pool)
    try:
        cast_vote(prop, request.user, bool(request.data.get("approve")))
    except PoolError as exc:
        return _err(exc)
    _audit(request.user, pool, "vote", {"proposal": str(prop.id),
                                        "approve": bool(request.data.get("approve"))})
    pool.refresh_from_db()
    return Response(serialize_pool(pool, request.user, True))


__all__ = ["PoolMember"]
