from __future__ import annotations

from rest_framework import serializers

from marketplace.models import CommissionCharge, Listing
from marketplace.services import track_record


def creator_name(user) -> str:
    """Public handle: first name if set, else an anonymous tag. Never the email."""
    first = (getattr(user, "full_name", "") or "").strip().split(" ")[0]
    return first or f"Trader {str(user.pk).replace('-', '')[:6]}"


class ListingSerializer(serializers.ModelSerializer):
    creator = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()
    bot = serializers.SerializerMethodField()
    track_record = serializers.SerializerMethodField()
    copies = serializers.SerializerMethodField()
    rating = serializers.SerializerMethodField()
    my_access = serializers.SerializerMethodField()

    class Meta:
        model = Listing
        fields = ("id", "title", "description", "commission_pct", "reveal_params", "status",
                  "created_at", "updated_at", "creator", "is_mine", "bot", "track_record",
                  "copies", "price_type", "price_zar", "rating", "my_access")
        read_only_fields = fields

    def _me(self):
        req = self.context.get("request")
        return req.user if req else None

    def get_creator(self, obj):
        return creator_name(obj.owner)

    def get_is_mine(self, obj):
        me = self._me()
        return bool(me and me.pk == obj.owner_id)

    def get_bot(self, obj):
        from bots.strategies import get_strategy

        b = obj.bot
        show = obj.reveal_params or self.get_is_mine(obj)
        return {
            "id": str(b.id) if self.get_is_mine(obj) else None,
            "venue": b.venue,
            "symbol": b.symbol,
            "interval": b.interval,
            "strategy_key": b.strategy_key,
            "strategy_name": get_strategy(b.strategy_key).display_name,
            "strategy_params": b.strategy_params if show else None,
            "allow_short": b.allow_short,
            "leverage": str(b.leverage),
            "stop_loss_pct": str(b.stop_loss_pct) if b.stop_loss_pct is not None else None,
            "take_profit_pct": str(b.take_profit_pct) if b.take_profit_pct is not None else None,
            "max_hold_minutes": b.max_hold_minutes,
            "max_position_pct": str(b.max_position_pct),
            "status": b.status,
        }

    def get_track_record(self, obj):
        cache = self.context.setdefault("_records", {})
        if obj.pk not in cache:
            cache[obj.pk] = track_record(obj.bot)
        return cache[obj.pk]

    def get_copies(self, obj):
        return obj.copies.count()

    def get_rating(self, obj):
        from django.db.models import Avg, Count

        agg = obj.reviews.aggregate(avg=Avg("rating"), n=Count("id"))
        return {"average": round(float(agg["avg"]), 1) if agg["avg"] else None,
                "count": agg["n"]}

    def get_my_access(self, obj):
        me = self._me()
        if not me or obj.price_type not in ("one_off", "monthly"):
            return None
        from marketplace.models import ListingAccess

        acc = ListingAccess.objects.filter(listing=obj, user=me).first()
        if acc is None:
            return {"active": me.pk == obj.owner_id, "expires_at": None}
        return {"active": acc.active, "expires_at": acc.expires_at}


class ChargeSerializer(serializers.ModelSerializer):
    listing_title = serializers.CharField(source="listing.title", read_only=True)

    class Meta:
        model = CommissionCharge
        fields = ("id", "listing", "listing_title", "profit_base", "rate_pct", "commission",
                  "platform_fee", "creator_amount", "status", "created_at", "settled_at",
                  "attempts", "last_failure")
