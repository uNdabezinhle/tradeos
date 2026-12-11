from __future__ import annotations

from decimal import Decimal, InvalidOperation

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from markets.models import ASSETS, PremiumAlert
from markets.premium import summary

ASSET_KEYS = {a for a, _ in ASSETS}
MAX_ALERTS = 10


def _alert(a: PremiumAlert) -> dict:
    return {"id": a.id, "asset": a.asset, "direction": a.direction,
            "threshold_pct": str(a.threshold_pct), "active": a.active,
            "last_fired_at": a.last_fired_at}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def premium(request):
    asset = (request.query_params.get("asset") or "BTC").upper()
    if asset not in ASSET_KEYS:
        return Response({"detail": f"asset must be one of {', '.join(sorted(ASSET_KEYS))}."},
                        status=status.HTTP_400_BAD_REQUEST)
    try:
        hours = max(1, min(int(request.query_params.get("hours", 168)), 24 * 90))
    except ValueError:
        hours = 168
    data = summary(asset, hours)
    data["alerts"] = [_alert(a) for a in request.user.premium_alerts.filter(asset=asset)]
    return Response(data)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def alerts(request):
    if request.method == "GET":
        return Response([_alert(a) for a in request.user.premium_alerts.all()])
    d = request.data
    asset = str(d.get("asset") or "BTC").upper()
    direction = d.get("direction")
    try:
        threshold = Decimal(str(d.get("threshold_pct")))
    except (InvalidOperation, TypeError):
        threshold = None
    if asset not in ASSET_KEYS or direction not in PremiumAlert.Direction.values \
            or threshold is None or not threshold.is_finite() or abs(threshold) > 50:
        return Response({"detail": "Give asset (BTC/ETH), direction (above/below) and "
                                   "threshold_pct between -50 and 50."},
                        status=status.HTTP_400_BAD_REQUEST)
    if request.user.premium_alerts.count() >= MAX_ALERTS:
        return Response({"detail": f"Up to {MAX_ALERTS} premium alerts."},
                        status=status.HTTP_400_BAD_REQUEST)
    a = PremiumAlert.objects.create(user=request.user, asset=asset, direction=direction,
                                    threshold_pct=threshold.quantize(Decimal("0.01")))
    return Response(_alert(a), status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def alert_delete(request, pk):
    n, _ = PremiumAlert.objects.filter(pk=pk, user=request.user).delete()
    if not n:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(status=status.HTTP_204_NO_CONTENT)



# ------------------------------------------------------------------ watchlist
def _watch(a) -> dict:
    from markets.watchlist import describe

    return {"id": a.id, "venue": a.venue, "symbol": a.symbol, "interval": a.interval,
            "condition": a.condition, "description": describe(a), "note": a.note,
            "repeat": a.repeat, "active": a.active, "armed": a.armed,
            "last_fired_at": a.last_fired_at, "last_error": a.last_error}


def _clean_watch(data, partial=False):
    from bots.rules import RuleError, validate_condition
    from brokers.markets import ALLOWED_INTERVALS, CATALOGUE

    out = {}
    if not partial or "venue" in data or "symbol" in data:
        venue = str(data.get("venue") or "binance")
        symbol = str(data.get("symbol") or "").upper()
        listed = {m.symbol for m in CATALOGUE.get(venue, [])}
        if venue not in CATALOGUE or symbol not in listed:
            raise ValueError("Pick a listed venue and pair.")
        out.update(venue=venue, symbol=symbol)
    if not partial or "interval" in data:
        interval = str(data.get("interval") or "1h")
        if interval not in ALLOWED_INTERVALS:
            raise ValueError(f"Interval must be one of {', '.join(sorted(ALLOWED_INTERVALS))}.")
        out["interval"] = interval
    if not partial or "condition" in data:
        try:
            out["condition"] = validate_condition(data.get("condition"))
        except RuleError as exc:
            raise ValueError(str(exc)) from exc
    for f in ("repeat", "active"):
        if f in data:
            out[f] = bool(data[f])
    if "note" in data:
        out["note"] = str(data["note"] or "")[:120]
    return out


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def watch_alerts(request):
    from markets.models import WatchAlert
    from markets.watchlist import MAX_PER_USER

    if request.method == "GET":
        return Response([_watch(a) for a in request.user.watch_alerts.all()])
    try:
        clean = _clean_watch(request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if request.user.watch_alerts.count() >= MAX_PER_USER:
        return Response({"detail": f"Up to {MAX_PER_USER} watchlist alerts."},
                        status=status.HTTP_400_BAD_REQUEST)
    a = WatchAlert.objects.create(user=request.user, **clean)
    return Response(_watch(a), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def watch_alert(request, pk):
    a = request.user.watch_alerts.filter(pk=pk).first()
    if a is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    if request.method == "DELETE":
        a.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    try:
        clean = _clean_watch(request.data, partial=True)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    for k, v in clean.items():
        setattr(a, k, v)
    if clean.get("active") or "condition" in clean:
        a.armed, a.last_candle_ts = True, None
    a.save()
    return Response(_watch(a))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def watch_check(request):
    """Evaluate a condition right now (preview before saving)."""
    from markets.watchlist import check_now

    try:
        clean = _clean_watch(request.data)
        return Response(check_now(clean["venue"], clean["symbol"], clean["interval"],
                                  clean["condition"]))
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as exc:
        return Response({"detail": f"Couldn't load prices: {exc}"},
                        status=status.HTTP_502_BAD_GATEWAY)



# ------------------------------------------------------------------ events
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def events(request):
    """GET upcoming market events (?days=30&regions=ZA,US); staff POST to add."""
    from django.utils.dateparse import parse_datetime

    from markets.events import upcoming
    from markets.models import EconomicEvent

    if request.method == "POST":
        if not request.user.is_staff:
            return Response({"detail": "Only staff can add events."},
                            status=status.HTTP_403_FORBIDDEN)
        d = request.data
        at = parse_datetime(str(d.get("at") or ""))
        if at is None or d.get("region") not in EconomicEvent.Region.values \
                or not str(d.get("title") or "").strip():
            return Response({"detail": "Give title, region (ZA/US/GLOBAL) and an ISO time "
                                       "with timezone."}, status=status.HTTP_400_BAD_REQUEST)
        ev, _ = EconomicEvent.objects.get_or_create(
            title=str(d["title"]).strip()[:120], at=at,
            defaults={"region": d["region"], "impact": d.get("impact", "high"),
                      "source_url": str(d.get("source_url") or "")[:200]})
        return Response({"id": ev.id}, status=status.HTTP_201_CREATED)
    try:
        days = max(1, min(int(request.query_params.get("days", 30)), 365))
    except ValueError:
        days = 30
    regions = [r for r in (request.query_params.get("regions") or "").upper().split(",") if r]
    return Response([{"id": e.id, "title": e.title, "region": e.region, "impact": e.impact,
                      "at": e.at, "source_url": e.source_url}
                     for e in upcoming(days, regions)])



# ------------------------------------------------------------------ demo gap bot
GAP_FIELDS = {
    "trade_size_zar": (Decimal("1000"), Decimal("10000000")),
    "min_edge_pct": (Decimal("-5"), Decimal("20")),
    "fee_pct": (Decimal("0"), Decimal("2")),
    "transfer_fee_zar": (Decimal("0"), Decimal("5000")),
}


def _gap_params(d) -> dict:
    from markets.models import GapBot

    out = {}
    for f, (lo, hi) in GAP_FIELDS.items():
        if f in d and d[f] not in (None, ""):
            try:
                v = Decimal(str(d[f]))
            except InvalidOperation as exc:
                raise ValueError(f"{f} must be a number.") from exc
            if not lo <= v <= hi:
                raise ValueError(f"{f} must be between {lo} and {hi}.")
            out[f] = v
    if "transfer_minutes" in d:
        try:
            m = int(d["transfer_minutes"])
        except (TypeError, ValueError) as exc:
            raise ValueError("transfer_minutes must be a whole number.") from exc
        if not 0 <= m <= 24 * 60:
            raise ValueError("transfer_minutes must be between 0 and 1440.")
        out["transfer_minutes"] = m
    if "direction" in d:
        if d["direction"] not in GapBot.Direction.values:
            raise ValueError("direction must be both, sell_luno or sell_binance.")
        out["direction"] = d["direction"]
    if "asset" in d:
        if str(d["asset"]).upper() not in ASSET_KEYS:
            raise ValueError("asset must be BTC or ETH.")
        out["asset"] = str(d["asset"]).upper()
    return out


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def gap_simulate(request):
    """Replay recorded samples with these settings (no bot created)."""
    from datetime import timedelta

    from django.utils import timezone

    from markets.gap import Params, simulate
    from markets.models import PremiumSample

    try:
        clean = _gap_params(request.data)
        days = max(1, min(int(request.data.get("days", 30)), 90))
        start = Decimal(str(request.data.get("starting_balance_zar", "100000")))
    except (ValueError, InvalidOperation) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    asset = clean.pop("asset", "BTC")
    samples = list(PremiumSample.objects.filter(
        asset=asset, taken_at__gte=timezone.now() - timedelta(days=days)).order_by("taken_at"))
    out = simulate(samples, Params(**clean), start)
    out.update({"asset": asset, "days": days, "samples": len(samples), "mode": "SIMULATED",
                "note": "Replays recorded 5-minute prices with your fee, transfer-fee and "
                        "transfer-time assumptions. Real fills, limits and exchange-control "
                        "rules will differ."})
    return Response(out)


def _gap_out(bot) -> dict:
    from markets.gap import report

    closed = list(bot.cycles.filter(status="closed").order_by("opened_at"))
    open_c = bot.cycles.filter(status="in_transit").first()
    rep = report([type("C", (), {
        "direction": c.direction, "size_zar": c.size_zar,
        "expected_edge_pct": c.expected_edge_pct, "opened_at": c.opened_at,
        "closed_at": c.closed_at, "pnl_zar": c.pnl_zar})() for c in closed],
        bot.starting_balance_zar, bot.balance_zar, open_c)
    return {"id": bot.id, "name": bot.name, "asset": bot.asset, "direction": bot.direction,
            "starting_balance_zar": str(bot.starting_balance_zar),
            "trade_size_zar": str(bot.trade_size_zar), "min_edge_pct": str(bot.min_edge_pct),
            "fee_pct": str(bot.fee_pct), "transfer_fee_zar": str(bot.transfer_fee_zar),
            "transfer_minutes": bot.transfer_minutes, "active": bot.active,
            "in_transit": {"direction": open_c.direction, "size_zar": str(open_c.size_zar),
                           "arrives_at": open_c.arrives_at} if open_c else None,
            **rep}


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def gap_bots(request):
    from markets.models import GapBot

    if request.method == "GET":
        return Response([_gap_out(b) for b in request.user.gap_bots.all()])
    try:
        clean = _gap_params(request.data)
        start = Decimal(str(request.data.get("starting_balance_zar", "100000")))
        if not Decimal("1000") <= start <= Decimal("100000000"):
            raise ValueError("starting_balance_zar must be between 1000 and 100000000.")
    except (ValueError, InvalidOperation) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if request.user.gap_bots.count() >= 5:
        return Response({"detail": "Up to 5 demo gap bots."}, status=status.HTTP_400_BAD_REQUEST)
    name = str(request.data.get("name") or f"{clean.get('asset', 'BTC')} gap bot")[:60]
    bot = GapBot.objects.create(user=request.user, name=name, starting_balance_zar=start,
                                balance_zar=start, **clean)
    return Response(_gap_out(bot), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def gap_bot(request, pk):
    bot = request.user.gap_bots.filter(pk=pk).first()
    if bot is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    if request.method == "DELETE":
        bot.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    try:
        clean = _gap_params({k: v for k, v in request.data.items() if k != "asset"})
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    for k, v in clean.items():
        setattr(bot, k, v)
    if "active" in request.data:
        bot.active = bool(request.data["active"])
    if "name" in request.data:
        bot.name = str(request.data["name"])[:60]
    bot.save()
    return Response(_gap_out(bot))
