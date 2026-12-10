"""Marketplace API: browse, publish, copy, earnings and my copies."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.db.models import Q, Sum
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import ControlAuditLog
from bots.models import Bot
from marketplace.models import CommissionCharge, Listing
from marketplace.serializers import ChargeSerializer, ListingSerializer
from marketplace.services import (
    MarketplaceError,
    copy_listing,
    demo_commission_preview,
    grace_days,
    has_overdue,
    max_commission,
    platform_share,
    publish,
    settle_for_subscriber,
    validate_commission,
    waive_charge,
)

DISCLAIMER = (
    "Track records come from each bot's own trade history (demo unless marked live). "
    "Past results don't guarantee future profit. Copied bots start on your demo wallet."
)


def _err(exc: MarketplaceError, code=status.HTTP_400_BAD_REQUEST):
    return Response({"detail": str(exc), "code": exc.code}, status=code)


class ListingViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                     mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = ListingSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "patch"]

    def get_queryset(self):
        user = self.request.user
        qs = Listing.objects.select_related("bot", "owner")
        if self.request.query_params.get("mine") in ("1", "true"):
            return qs.filter(owner=user)
        return qs.filter(Q(status=Listing.Status.PUBLISHED) | Q(owner=user))

    def list(self, request, *args, **kwargs):
        listings = list(self.get_queryset())
        ser = self.get_serializer(listings, many=True)
        rows = ser.data
        sort = request.query_params.get("sort", "return")
        if sort == "return":
            rows = sorted(rows, key=lambda r: Decimal(r["track_record"]["total_return_pct"]),
                          reverse=True)
        elif sort == "copies":
            rows = sorted(rows, key=lambda r: r["copies"], reverse=True)
        elif sort == "commission":
            rows = sorted(rows, key=lambda r: Decimal(r["commission_pct"]))
        return Response({
            "results": rows,
            "max_commission_pct": str(max_commission()),
            "platform_share_pct": str(platform_share()),
            "disclaimer": DISCLAIMER,
        })

    def create(self, request, *args, **kwargs):
        try:
            bot = Bot.objects.get(id=request.data.get("bot_id"), owner=request.user)
        except (Bot.DoesNotExist, ValueError, Exception):
            return Response({"detail": "Bot not found.", "code": "bot_not_found"},
                            status=status.HTTP_404_NOT_FOUND)
        try:
            listing = publish(
                request.user, bot,
                title=request.data.get("title", ""),
                description=request.data.get("description", ""),
                commission_pct=request.data.get("commission_pct", "0"),
                reveal_params=bool(request.data.get("reveal_params", False)),
            )
        except MarketplaceError as exc:
            return _err(exc)
        ControlAuditLog.objects.create(user=request.user, bot_id=bot.id, action="listing.publish",
                                       detail={"listing_id": str(listing.id),
                                               "commission_pct": str(listing.commission_pct)})
        return Response(self.get_serializer(listing).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        listing = self.get_object()
        if listing.owner_id != request.user.id:
            return Response({"detail": "Only the creator can edit this listing."},
                            status=status.HTTP_403_FORBIDDEN)
        fields = []
        try:
            if "title" in request.data:
                title = str(request.data["title"]).strip()
                if len(title) < 3:
                    raise MarketplaceError("Title must be 3–80 characters.", "bad_title")
                listing.title = title[:80]
                fields.append("title")
            if "description" in request.data:
                listing.description = str(request.data["description"])[:2000]
                fields.append("description")
            if "commission_pct" in request.data:
                # New rate applies to new copies only; existing copiers keep theirs.
                listing.commission_pct = validate_commission(request.data["commission_pct"])
                fields.append("commission_pct")
            if "reveal_params" in request.data:
                listing.reveal_params = bool(request.data["reveal_params"])
                fields.append("reveal_params")
            if "status" in request.data:
                if request.data["status"] not in Listing.Status.values:
                    raise MarketplaceError("Status must be published or unlisted.", "bad_status")
                listing.status = request.data["status"]
                fields.append("status")
        except MarketplaceError as exc:
            return _err(exc)
        if fields:
            listing.save(update_fields=[*fields, "updated_at"])
            ControlAuditLog.objects.create(user=request.user, bot_id=listing.bot_id,
                                           action="listing.update", detail={"fields": fields})
        return Response(self.get_serializer(listing).data)

    def update(self, request, *args, **kwargs):  # PUT not supported
        return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)

    @action(detail=True, methods=["post"])
    def copy(self, request, pk=None):
        listing = self.get_object()
        alloc = request.data.get("allocation")
        try:
            allocation = Decimal(str(alloc)) if alloc not in (None, "") else None
        except InvalidOperation:
            return Response({"detail": "Invalid allocation."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            bot = copy_listing(request.user, listing, name=request.data.get("name"),
                               allocation=allocation)
        except MarketplaceError as exc:
            return _err(exc, status.HTTP_403_FORBIDDEN if exc.code == "tier_limit"
                        else status.HTTP_400_BAD_REQUEST)
        except Exception as exc:  # wallet errors (insufficient cash, ...)
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        ControlAuditLog.objects.create(user=request.user, bot_id=bot.id, action="listing.copy",
                                       detail={"listing_id": str(listing.id),
                                               "commission_pct": str(bot.commission_pct)})
        from bots.serializers import BotSerializer

        return Response(BotSerializer(bot, context={"request": request}).data,
                        status=status.HTTP_201_CREATED)


def _sum(qs, field):
    return str((qs.aggregate(v=Sum(field))["v"] or Decimal("0")).quantize(Decimal("0.01")))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def earnings(request):
    """Creator view: copies and commission per listing."""
    rows = []
    for listing in Listing.objects.filter(owner=request.user).select_related("bot"):
        charges = CommissionCharge.objects.filter(listing=listing)
        copies = listing.copies.all()
        rows.append({
            "listing_id": str(listing.id),
            "title": listing.title,
            "status": listing.status,
            "commission_pct": str(listing.commission_pct),
            "copies": copies.count(),
            "live_copies": copies.filter(execution_mode=Bot.ExecutionMode.LIVE).count(),
            "accrued": _sum(charges.filter(status=CommissionCharge.Status.ACCRUED),
                            "creator_amount"),
            "settled": _sum(charges.filter(status=CommissionCharge.Status.SETTLED),
                            "creator_amount"),
            "platform_fees": _sum(charges, "platform_fee"),
        })
    mine = CommissionCharge.objects.filter(creator=request.user)
    return Response({
        "listings": rows,
        "total_accrued": _sum(mine.filter(status=CommissionCharge.Status.ACCRUED), "creator_amount"),
        "total_settled": _sum(mine.filter(status=CommissionCharge.Status.SETTLED), "creator_amount"),
        "platform_share_pct": str(platform_share()),
        "recent": ChargeSerializer(mine[:20], many=True).data,
        "note": "Commission accrues on live copies' profits above their previous best "
                "and is paid into your wallet when the copier's wallet covers it.",
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_copies(request):
    """Subscriber view: bots copied from the marketplace and commission owed."""
    rows = []
    for bot in Bot.objects.filter(owner=request.user, source_listing__isnull=False) \
            .select_related("source_listing"):
        owed = CommissionCharge.objects.filter(bot=bot, status=CommissionCharge.Status.ACCRUED)
        rows.append({
            "bot_id": str(bot.id),
            "name": bot.name,
            "listing_id": str(bot.source_listing_id),
            "listing_title": bot.source_listing.title,
            "commission_pct": str(bot.commission_pct),
            "execution_mode": bot.execution_mode,
            "owed": _sum(owed, "commission"),
            "demo_preview": str(demo_commission_preview(bot).quantize(Decimal("0.01")))
            if bot.execution_mode != Bot.ExecutionMode.LIVE else None,
        })
    owed = CommissionCharge.objects.filter(subscriber=request.user,
                                           status=CommissionCharge.Status.ACCRUED)
    return Response({
        "copies": rows,
        "total_owed": _sum(owed, "commission"),
        "overdue": has_overdue(request.user),
        "grace_days": grace_days(),
        "unpaid": ChargeSerializer(owed.order_by("created_at")[:20], many=True).data,
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def settle(request):
    """Subscriber pays outstanding commission now from their wallet cash."""
    result = settle_for_subscriber(request.user)
    if result["settled"]:
        ControlAuditLog.objects.create(user=request.user, action="commission.settle",
                                       detail={"settled": result["settled"],
                                               "paid": result["paid"]})
    code = status.HTTP_200_OK
    if result["outstanding_count"] and not result["settled"]:
        code = status.HTTP_402_PAYMENT_REQUIRED
        result["detail"] = result["shortfall_reason"] or "Not enough wallet cash."
    return Response(result, status=code)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def waive(request, charge_id):
    """Creator forgives an unpaid commission."""
    charge = CommissionCharge.objects.filter(pk=charge_id, creator=request.user).first()
    if charge is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    try:
        charge = waive_charge(charge, request.user)
    except MarketplaceError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=status.HTTP_409_CONFLICT)
    ControlAuditLog.objects.create(user=request.user, bot_id=charge.bot_id,
                                   action="commission.waive",
                                   detail={"charge_id": str(charge.id),
                                           "commission": str(charge.commission)})
    return Response(ChargeSerializer(charge).data)
