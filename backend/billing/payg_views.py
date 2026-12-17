"""Pay-as-you-go API: catalogue, buy credit packs / add-ons, verify, history;
exchange referral links."""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from billing import payments as pay
from billing.models import Purchase, ReferralClick


def _err(exc: pay.PaymentError):
    code = status.HTTP_402_PAYMENT_REQUIRED if isinstance(exc, pay.PaymentRequired) else (
        status.HTTP_503_SERVICE_UNAVAILABLE if exc.code == "payments_off"
        else status.HTTP_400_BAD_REQUEST)
    return Response({"detail": str(exc), "code": exc.code}, status=code)


def _purchase_row(p: Purchase) -> dict:
    return {"reference": p.reference, "kind": p.kind, "description": p.description,
            "amount_zar": str(p.amount_zar), "status": p.status, "sandbox": p.sandbox,
            "created_at": p.created_at, "paid_at": p.paid_at}


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def catalog(request):
    return Response({
        "mode": pay.mode(),
        "credit_packs": [{"key": k, **v} for k, v in pay.CREDIT_PACKS.items()],
        "addons": [{"key": k, **v} for k, v in pay.ADDONS.items()],
        "addon_days": pay.ADDON_DAYS,
        "usage": pay.allowance_status(request.user),
        "active_addons": pay.active_addons(request.user),
        "extra_bot_slots": pay.extra_bot_slots(request.user),
        "fast_bots": pay.has_fast_bots(request.user),
    })


@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated])
def purchases(request):
    if request.method == "GET":
        rows = Purchase.objects.filter(user=request.user)[:50]
        return Response([_purchase_row(p) for p in rows])
    kind = str(request.data.get("kind") or "")
    callback = str(request.data.get("callback_url") or "")[:300]
    try:
        if kind == "credits":
            pack = pay.CREDIT_PACKS.get(str(request.data.get("pack") or ""))
            if pack is None:
                raise pay.PaymentError("Choose a credit pack.", "bad_pack")
            p, url = pay.start_purchase(
                request.user, Purchase.Kind.CREDITS, item={"credits": pack["credits"]},
                amount_zar=Decimal(pack["price_zar"]), description=pack["label"],
                callback_url=callback)
        elif kind in pay.ADDONS:
            addon = pay.ADDONS[kind]
            try:
                qty = int(request.data.get("quantity") or 1)
            except (TypeError, ValueError):
                qty = 0
            if not 1 <= qty <= addon["max_quantity"]:
                raise pay.PaymentError(
                    f"Quantity must be 1–{addon['max_quantity']}.", "bad_quantity")
            if kind == "fast_bots" and pay._tier_key(request.user) in pay.FAST_INCLUDED:
                raise pay.PaymentError("Your plan already includes fast bots.", "included")
            label = addon["label"] + (f" × {qty}" if qty > 1 else "") + f" ({pay.ADDON_DAYS} days)"
            p, url = pay.start_purchase(
                request.user, kind, item={"quantity": qty},
                amount_zar=Decimal(addon["price_zar"] * qty), description=label,
                callback_url=callback)
        else:
            raise pay.PaymentError("Unknown item.", "bad_kind")
    except pay.PaymentError as exc:
        return _err(exc)
    return Response({**_purchase_row(p), "authorization_url": url},
                    status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def purchase_verify(request, reference: str):
    try:
        p = pay.verify_purchase(request.user, reference)
    except pay.PaymentError as exc:
        return _err(exc)
    return Response(_purchase_row(p))


# ------------------------------------------------------------------ referrals
REFERRAL_VENUES = {
    "binance": ("Binance", "BINANCE_REFERRAL_URL",
                "Crypto spot and futures. Create API keys with withdrawals off."),
    "luno": ("Luno", "LUNO_REFERRAL_URL", "Buy crypto with rand (ZAR)."),
    "alpaca": ("Alpaca", "ALPACA_REFERRAL_URL", "US stocks and ETFs."),
    "metatrader": ("MetaApi", "METAAPI_REFERRAL_URL",
                   "Connects your MetaTrader broker account to TRADΞOS."),
}
DISCLOSURE = "TRADΞOS may earn a commission if you open an account through these links."


def _links() -> list[dict]:
    rows = []
    for venue, (name, setting, blurb) in REFERRAL_VENUES.items():
        url = str(getattr(settings, setting, "") or "").strip()
        if url.startswith("https://"):
            rows.append({"venue": venue, "name": name, "url": url, "blurb": blurb})
    return rows


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def referrals(request):
    return Response({"links": _links(), "disclosure": DISCLOSURE})


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def referral_click(request, venue: str):
    if venue not in {r["venue"] for r in _links()}:
        return Response({"detail": "Unknown referral."}, status=404)
    ReferralClick.objects.create(user=request.user, venue=venue)
    return Response(status=status.HTTP_204_NO_CONTENT)
