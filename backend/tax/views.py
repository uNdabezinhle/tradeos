from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from tax.report import build, current_tax_year, to_csv


def _jsonable(report: dict) -> dict:
    from decimal import Decimal

    def conv(v):
        if isinstance(v, Decimal):
            return str(v)
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, list):
            return [conv(x) for x in v]
        return v

    return conv(report)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tax_report(request):
    """GET /api/v1/tax/report/?year=2027&mode=live&export=csv

    (Not ?format=csv: DRF reserves `format` for content negotiation.)
    """
    try:
        year = int(request.query_params.get("year") or current_tax_year())
    except ValueError:
        return Response({"detail": "year must be a number like 2027."},
                        status=status.HTTP_400_BAD_REQUEST)
    if not 2015 <= year <= current_tax_year() + 1:
        return Response({"detail": "Unsupported tax year."}, status=status.HTTP_400_BAD_REQUEST)
    mode = request.query_params.get("mode", "live")
    if mode not in ("live", "shadow"):
        return Response({"detail": "mode must be live or shadow."},
                        status=status.HTTP_400_BAD_REQUEST)
    report = build(request.user, year, mode=mode)
    if request.query_params.get("export") == "csv":
        resp = HttpResponse(to_csv(report), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="tradeos-tax-{year}-{mode}.csv"'
        return resp
    data = _jsonable(report)
    if request.query_params.get("lines") not in ("1", "true"):
        data["lines"] = {k: v[:200] for k, v in data["lines"].items()}
    return Response(data)
