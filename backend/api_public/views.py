"""
Public API (Pro/Desk) — read-focused portfolio endpoints.

Auth: X-API-Key: tos_...
"""

from __future__ import annotations

from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from api_public.auth import TradeosApiKeyAuthentication
from billing.enforcement import user_tier
from bots.models import Bot, Trade
from bots.serializers import BotSerializer, TradeSerializer


class PublicApiPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        return user_tier(request.user).api_access


class PublicBotListView(APIView):
    authentication_classes = [TradeosApiKeyAuthentication]
    permission_classes = [PublicApiPermission]

    def get(self, request):
        qs = Bot.objects.filter(owner=request.user).prefetch_related(
            "positions", "equity_snapshots"
        )
        return Response(BotSerializer(qs, many=True, context={"request": request}).data)


class PublicBotDetailView(APIView):
    authentication_classes = [TradeosApiKeyAuthentication]
    permission_classes = [PublicApiPermission]

    def get(self, request, bot_id):
        try:
            bot = Bot.objects.prefetch_related("positions", "equity_snapshots").get(
                id=bot_id, owner=request.user
            )
        except Bot.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)
        return Response(BotSerializer(bot, context={"request": request}).data)


class PublicBotTradesView(APIView):
    authentication_classes = [TradeosApiKeyAuthentication]
    permission_classes = [PublicApiPermission]

    def get(self, request, bot_id):
        try:
            bot = Bot.objects.get(id=bot_id, owner=request.user)
        except Bot.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)
        qs = Trade.objects.filter(bot=bot)[:200]
        return Response(TradeSerializer(qs, many=True).data)
