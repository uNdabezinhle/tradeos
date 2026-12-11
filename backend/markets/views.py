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
