from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from competitions.models import Competition, Entry
from competitions.services import CompetitionError, join, leave, phase_now, standings

NOTE = ("Contests use simulated trading on live prices. No money is staked or won; "
        "rankings are for fun and learning.")


def _out(c: Competition, user, with_standings: bool = False) -> dict:
    mine = c.entries.filter(user=user).first()
    data = {
        "id": str(c.id), "name": c.name, "description": c.description,
        "starts_at": c.starts_at, "ends_at": c.ends_at, "phase": phase_now(c),
        "venue": c.venue, "symbols": c.symbols, "intervals": c.intervals,
        "starting_balance": str(c.starting_balance), "metric": c.metric,
        "min_trades": c.min_trades, "entries": c.entries.count(),
        "max_entries": c.max_entries,
        "my_entry": {"id": str(mine.id), "nickname": mine.nickname, "bot_id": str(mine.bot_id),
                     "final_rank": mine.final_rank} if mine else None,
        "note": NOTE,
    }
    if with_standings:
        rows = standings(c)
        data["standings"] = [{k: v for k, v in r.items() if k != "score"} for r in rows[:200]]
    return data


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def competitions(request):
    if request.method == "GET":
        qs = Competition.objects.all()[:50]
        return Response([_out(c, request.user) for c in qs])
    if not request.user.is_staff:
        return Response({"detail": "Only staff can create competitions."},
                        status=status.HTTP_403_FORBIDDEN)
    d = request.data
    try:
        starts = parse_datetime(str(d.get("starts_at") or "")) or timezone.now()
        ends = parse_datetime(str(d.get("ends_at") or "")) or starts + timedelta(days=7)
        if timezone.is_naive(starts):
            starts = timezone.make_aware(starts)
        if timezone.is_naive(ends):
            ends = timezone.make_aware(ends)
        if ends <= starts + timedelta(hours=1):
            raise ValueError("A competition must run for at least an hour.")
        balance = Decimal(str(d.get("starting_balance", "10000")))
        if balance <= 0:
            raise ValueError("starting_balance must be positive.")
        metric = d.get("metric", "return")
        if metric not in Competition.Metric.values:
            raise ValueError("metric must be return or calmar.")
        name = str(d.get("name") or "").strip()[:80]
        if not name:
            raise ValueError("Give it a name.")
    except (ValueError, InvalidOperation) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    c = Competition.objects.create(
        name=name, description=str(d.get("description") or "")[:2000], created_by=request.user,
        starts_at=starts, ends_at=ends, venue=str(d.get("venue") or "binance"),
        symbols=list(d.get("symbols") or []), intervals=list(d.get("intervals") or []),
        starting_balance=balance, metric=metric, min_trades=int(d.get("min_trades", 3)),
        max_entries=int(d.get("max_entries", 500)),
    )
    return Response(_out(c, request.user), status=status.HTTP_201_CREATED)


def _get(pk):
    return Competition.objects.filter(pk=pk).first()


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def detail(request, pk):
    c = _get(pk)
    if c is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(_out(c, request.user, with_standings=True))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def join_view(request, pk):
    c = _get(pk)
    if c is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    try:
        join(c, request.user, request.data)
    except CompetitionError as exc:
        return Response({"detail": str(exc), "code": exc.code},
                        status=status.HTTP_400_BAD_REQUEST)
    return Response(_out(c, request.user, with_standings=True), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def leave_view(request, pk):
    entry = Entry.objects.filter(competition_id=pk, user=request.user).first()
    if entry is None:
        return Response({"detail": "You haven't entered."}, status=status.HTTP_404_NOT_FOUND)
    try:
        leave(entry)
    except CompetitionError as exc:
        return Response({"detail": str(exc), "code": exc.code},
                        status=status.HTTP_409_CONFLICT)
    return Response(status=status.HTTP_204_NO_CONTENT)
