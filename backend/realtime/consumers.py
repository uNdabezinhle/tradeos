"""Thin WebSocket frames — change notifications only (ADR-007)."""

from __future__ import annotations

from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from rest_framework_simplejwt.tokens import AccessToken


class FeedConsumer(AsyncJsonWebsocketConsumer):
    group_name: str | None = None

    async def connect(self):
        user_id = await self._user_id_from_query()
        await self.accept()
        if user_id:
            self.group_name = f"user_{user_id}"
            await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.send_json({"type": "connected", "authenticated": bool(user_id)})

    async def disconnect(self, code):
        if self.group_name:
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def bot_tick(self, event):
        await self.send_json(
            {
                "type": "bot.tick",
                "bot_id": event.get("bot_id"),
                "equity": event.get("equity"),
                "intent": event.get("intent"),
            }
        )

    async def _user_id_from_query(self) -> str | None:
        qs = parse_qs(self.scope.get("query_string", b"").decode())
        token = (qs.get("token") or [None])[0]
        if not token:
            return None
        return await self._resolve_user_id(token)

    @database_sync_to_async
    def _resolve_user_id(self, token: str) -> str | None:
        from django.conf import settings

        if settings.KEYCLOAK_ENABLED:
            from accounts.keycloak import looks_like_keycloak_token, resolve_user, verify_token

            if looks_like_keycloak_token(token):
                try:
                    return str(resolve_user(verify_token(token)).id)
                except Exception:
                    return None
        if not settings.LEGACY_AUTH_ENABLED:
            return None
        try:
            access = AccessToken(token)
            return str(access["user_id"])
        except Exception:
            return None
