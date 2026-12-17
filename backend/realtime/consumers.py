"""WebSocket feed (ADR-007).

Every connection joins its user's group and receives small ``bot.tick``
frames whenever one of the user's bots ticks.

Live view (opt-in per bot): a client sends ``{"type": "subscribe", "bot_id": …}``
for a bot it owns and receives

* ``bot.snapshot`` once: recent closed candles, equity history, fills,
  position and tick timing, so the chart starts populated;
* ``market.quote`` every few seconds: bid/ask/mid from the venue's public
  market data (cached briefly so many viewers share one upstream call);
* ``bot.tick`` frames as before, now with mark price, decision and any fill.

``{"type": "unsubscribe", "bot_id": …}`` or disconnecting stops the stream.
"""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from rest_framework_simplejwt.tokens import AccessToken

logger = logging.getLogger("realtime")

QUOTE_INTERVAL_SECONDS = 3.0
QUOTE_CACHE_SECONDS = 2
MAX_SUBSCRIPTIONS = 3
SNAPSHOT_CANDLES = 120
SNAPSHOT_EQUITY_POINTS = 300


class FeedConsumer(AsyncJsonWebsocketConsumer):
    group_name: str | None = None

    async def connect(self):
        self.user_id = await self._user_id_from_query()
        self.subscriptions: dict[str, asyncio.Task] = {}
        await self.accept()
        if self.user_id:
            self.group_name = f"user_{self.user_id}"
            await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.send_json({"type": "connected", "authenticated": bool(self.user_id)})

    async def disconnect(self, code):
        for task in getattr(self, "subscriptions", {}).values():
            task.cancel()
        if self.group_name:
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        if kind == "ping":
            await self.send_json({"type": "pong"})
        elif kind == "subscribe":
            await self._subscribe(str(content.get("bot_id") or ""))
        elif kind == "unsubscribe":
            self._unsubscribe(str(content.get("bot_id") or ""))

    # ------------------------------------------------------------------ group events
    async def notification_new(self, event):
        frame = {k: v for k, v in event.items() if k != "type"}
        await self.send_json({"type": "notification", **frame})

    async def bot_tick(self, event):
        frame = {k: v for k, v in event.items() if k != "type"}
        await self.send_json({"type": "bot.tick", **frame})

    # ------------------------------------------------------------------ live view
    async def _subscribe(self, bot_id: str) -> None:
        if not self.user_id:
            await self._error(bot_id, "Sign in to use the live view.", "unauthenticated")
            return
        if bot_id in self.subscriptions:
            return
        if len(self.subscriptions) >= MAX_SUBSCRIPTIONS:
            await self._error(bot_id, f"At most {MAX_SUBSCRIPTIONS} live views per connection.",
                              "too_many_subscriptions")
            return
        bot = await self._owned_bot(bot_id)
        if bot is None:
            await self._error(bot_id, "Bot not found.", "not_found")
            return
        snapshot = await self._snapshot(bot)
        await self.send_json({"type": "bot.snapshot", **snapshot})
        self.subscriptions[bot_id] = asyncio.create_task(self._quote_loop(bot))

    def _unsubscribe(self, bot_id: str) -> None:
        task = self.subscriptions.pop(bot_id, None)
        if task:
            task.cancel()

    async def _error(self, bot_id: str, detail: str, code: str) -> None:
        await self.send_json({"type": "error", "bot_id": bot_id, "detail": detail, "code": code})

    async def _quote_loop(self, bot) -> None:
        failures = 0
        while True:
            try:
                quote = await fetch_quote(bot.venue, bot.symbol, bot.owner_id)
                failures = 0
                await self.send_json({"type": "market.quote", "bot_id": str(bot.id), **quote})
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # venue hiccup: tell the client, back off
                failures += 1
                logger.info("Live quote failed for %s: %s", bot.symbol, exc)
                if failures in (1, 5):
                    await self._error(str(bot.id), "Live prices are unavailable right now.",
                                      "quote_unavailable")
            await asyncio.sleep(QUOTE_INTERVAL_SECONDS * min(1 + failures, 10))

    @database_sync_to_async
    def _owned_bot(self, bot_id: str):
        from bots.models import Bot

        try:
            return Bot.objects.get(id=bot_id, owner_id=self.user_id)
        except Exception:  # missing, not owned, or not a UUID
            return None

    async def _snapshot(self, bot) -> dict:
        data = await _db_snapshot(bot)
        try:
            data["candles"] = await fetch_candles(bot.venue, bot.symbol, bot.interval, bot.owner_id)
        except Exception as exc:
            logger.info("Snapshot candles failed for %s: %s", bot.symbol, exc)
            data["candles"] = []
        return data

    # ------------------------------------------------------------------ auth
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
            from accounts.sessions import SID_CLAIM, is_revoked

            if is_revoked(access.get(SID_CLAIM)):
                return None
            return str(access["user_id"])
        except Exception:
            return None


# ---------------------------------------------------------------------- helpers
@database_sync_to_async
def _db_snapshot(bot) -> dict:
    from datetime import timedelta

    from bots.models import EquitySnapshot, Trade
    from bots.tasks import INTERVAL_SECONDS

    bot.refresh_from_db()
    equity = list(
        EquitySnapshot.objects.filter(bot=bot)
        .order_by("-taken_at")
        .values_list("taken_at", "equity", "mark_price")[:SNAPSHOT_EQUITY_POINTS]
    )
    equity.reverse()
    trades = list(
        Trade.objects.filter(bot=bot)
        .order_by("-executed_at")
        .values_list("executed_at", "side", "price", "quantity", "signal_reason")[:50]
    )
    trades.reverse()
    from marketplace.services import redact_reason, strategy_hidden

    if strategy_hidden(bot):
        trades = [(t, s, p, q, redact_reason(r)) for t, s, p, q, r in trades]
    pos = bot.positions.filter(symbol=bot.symbol).first()
    step = INTERVAL_SECONDS.get(bot.interval, 3600)
    next_tick = bot.last_tick_at + timedelta(seconds=step) if bot.last_tick_at else None
    return {
        "bot_id": str(bot.id),
        "name": bot.name,
        "symbol": bot.symbol,
        "venue": bot.venue,
        "interval": bot.interval,
        "status": bot.status,
        "execution_mode": bot.execution_mode,
        "allocation": str(bot.allocation),
        "last_tick_at": bot.last_tick_at.isoformat() if bot.last_tick_at else None,
        "next_tick_at": next_tick.isoformat() if next_tick else None,
        "position": {
            "quantity": str(pos.quantity) if pos else "0",
            "average_entry": str(pos.average_entry) if pos else "0",
        },
        "equity": [
            {"t": t.isoformat(), "equity": str(e), "mark": str(m) if m is not None else None}
            for t, e, m in equity
        ],
        "trades": [
            {"t": t.isoformat(), "side": s, "price": str(p), "quantity": str(q), "reason": r}
            for t, s, p, q, r in trades
        ],
    }


async def _close(adapter) -> None:
    """Release the adapter's pooled HTTP client (one is built per fetch)."""
    aclose = getattr(adapter, "aclose", None)
    if callable(aclose):
        await aclose()


async def _adapter(venue: str, owner_id):
    from asgiref.sync import sync_to_async

    from bots.venues import data_adapter

    return await sync_to_async(data_adapter)(venue, owner_id)


async def fetch_quote(venue: str, symbol: str, owner_id=None) -> dict:
    """Public quote, cached for a moment so concurrent viewers share it."""
    from asgiref.sync import sync_to_async
    from django.core.cache import cache

    from brokers.markets import CREDENTIAL_DATA_VENUES

    # Broker-specific feeds (MetaTrader) are per user; public feeds are shared.
    scope = f":{owner_id}" if venue in CREDENTIAL_DATA_VENUES else ""
    key = f"live-quote:{venue}:{symbol}{scope}"
    cached = await sync_to_async(cache.get)(key)
    if cached:
        return cached
    adapter = await _adapter(venue, owner_id)
    try:
        quote = await adapter.get_quote(symbol)
    finally:
        await _close(adapter)
    data = {
        "symbol": symbol,
        "bid": str(quote.bid),
        "ask": str(quote.ask),
        "mid": str(quote.mid),
        "ts": quote.ts,
    }
    await sync_to_async(cache.set)(key, data, QUOTE_CACHE_SECONDS)
    return data


async def fetch_candles(venue: str, symbol: str, interval: str, owner_id=None) -> list[dict]:
    import time

    from bots.tasks import INTERVAL_SECONDS

    adapter = await _adapter(venue, owner_id)
    try:
        candles = await adapter.get_candles(symbol, interval, limit=SNAPSHOT_CANDLES)
    finally:
        await _close(adapter)
    step = INTERVAL_SECONDS.get(interval, 3600)
    now = int(time.time())
    return [
        {"t": c.ts, "o": str(c.open), "h": str(c.high), "l": str(c.low), "c": str(c.close)}
        for c in candles
        if c.ts + step <= now  # closed bars only, like the engine and backtests
    ]
