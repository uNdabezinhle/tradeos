"""Bot CRUD, controls, strategies, trades, equity."""

from __future__ import annotations

from django.conf import settings
from rest_framework import status, viewsets
from rest_framework.decorators import (
    action,
    api_view,
    authentication_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.models import ControlAuditLog
from billing.payments import metered
from bots.models import Bot, EquitySnapshot, Trade
from bots.serializers import BotSerializer, EquitySerializer, TradeSerializer
from bots.strategies import list_strategies


class BotViewSet(viewsets.ModelViewSet):
    serializer_class = BotSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Bot.objects.filter(owner=self.request.user).prefetch_related(
            "positions", "equity_snapshots"
        )

    def _audit(self, bot, action: str, detail: dict | None = None):
        ControlAuditLog.objects.create(
            user=self.request.user,
            bot_id=bot.id,
            action=action,
            detail=detail or {},
        )

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        bot = self.get_object()
        if bot.allocation <= 0:
            return Response(
                {"detail": "Cannot start a bot with zero allocation."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if bot.execution_mode == Bot.ExecutionMode.LIVE:
            from bots.live_gates import LiveGateError, assert_live_bot_ready

            try:
                assert_live_bot_ready(request.user, bot)
            except LiveGateError as exc:
                return Response(
                    {"detail": str(exc), "code": exc.code},
                    status=status.HTTP_403_FORBIDDEN,
                )
        if hasattr(bot, "competition_entry"):
            from competitions.services import phase_now

            if phase_now(bot.competition_entry.competition) != "active":
                return Response({"detail": "This competition isn't running.",
                                 "code": "competition"}, status=status.HTTP_403_FORBIDDEN)
        from bots.guard import start_block_reason

        blocked = start_block_reason(request.user, bot)
        if blocked:
            return Response({"detail": blocked, "code": "risk_guard"},
                            status=status.HTTP_403_FORBIDDEN)
        from billing.enforcement import TierLimitError, assert_can_start_bot

        try:
            assert_can_start_bot(request.user, bot)
        except TierLimitError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_403_FORBIDDEN,
            )
        bot.status = Bot.Status.RUNNING
        bot.last_error = ""
        bot.save(update_fields=["status", "last_error", "updated_at"])
        self._audit(bot, "bot.start")
        # Immediate first tick (E4-03)
        from django.conf import settings

        from bots.engine import run_tick_sync
        from bots.tasks import tick_bot

        if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False) or settings.DEBUG:
            # Sync path for local/dev and tests so start is deterministic.
            run_tick_sync(bot.id)
        else:
            tick_bot.delay(str(bot.id))
        bot.refresh_from_db()
        return Response(BotSerializer(bot, context={"request": request}).data)

    @action(detail=True, methods=["get", "post", "delete"])
    def webhook(self, request, pk=None):
        """TradingView alert URL: GET status, POST (re)issue, DELETE disable."""
        from bots.models import WebhookEndpoint, WebhookSignal
        from bots.webhooks import WebhookError, issue, message_template, url_for

        bot = self.get_object()
        ep = WebhookEndpoint.objects.filter(bot=bot).first()
        if request.method == "POST":
            try:
                ep, token = issue(bot)
            except WebhookError as exc:
                return Response({"detail": str(exc), "code": exc.code},
                                status=status.HTTP_400_BAD_REQUEST)
            self._audit(bot, "webhook.issue", {"hint": ep.token_hint})
            return Response({
                "enabled": True, "url": url_for(token), "token_hint": ep.token_hint,
                "message": message_template(bot.allow_short),
                "note": "Copy the URL now: it won't be shown again. Paste it into the "
                        "TradingView alert's Webhook URL and the message into Message.",
            }, status=status.HTTP_201_CREATED)
        if request.method == "DELETE":
            if ep:
                ep.enabled = False
                ep.save(update_fields=["enabled"])
                self._audit(bot, "webhook.disable", {})
            return Response(status=status.HTTP_204_NO_CONTENT)
        signals = WebhookSignal.objects.filter(bot=bot)[:20]
        return Response({
            "enabled": bool(ep and ep.enabled),
            "token_hint": ep.token_hint if ep else None,
            "last_used_at": ep.last_used_at if ep else None,
            "message": message_template(bot.allow_short),
            "signals": [{"id": str(x.id), "action": x.action, "status": x.status,
                         "detail": x.detail, "created_at": x.created_at} for x in signals],
        })

    @action(detail=True, methods=["get"])
    def graduation(self, request, pk=None):
        """Demo → live checklist, plus what else blocks promotion right now."""
        from bots.graduation import evaluate

        bot = self.get_object()
        data = evaluate(bot)
        data["blockers"] = self._promotion_blockers(request.user, bot) if data["eligible"] else []
        data["can_promote"] = data["eligible"] and not data["blockers"]
        return Response(data)

    def _promotion_blockers(self, user, bot) -> list[str]:
        from bots.live_gates import LiveGateError, assert_live_bot_ready

        blockers = []
        if not getattr(settings, "LIVE_TRADING_ENABLED", False):
            blockers.append("Live trading is switched off on this server.")
        try:
            assert_live_bot_ready(user, bot)
        except LiveGateError as exc:
            blockers.append(str(exc))
        if bot.venue == "paper":
            blockers.append("Paper bots have no real exchange; recreate it on a real venue.")
        if hasattr(bot, "competition_entry"):
            blockers.append("Competition bots stay on the demo wallet.")
        if hasattr(bot, "pool") and not (
            getattr(settings, "POOLS_LIVE_ENABLED", False)
            and getattr(settings, "LEGAL_LIVE_APPROVED", False)
        ):
            blockers.append(
                "This bot trades a community pool. Pooling members' money for real trading "
                "needs regulatory approval and is switched off (POOLS_LIVE_ENABLED)."
            )
        if bot.source_listing_id:
            from marketplace.services import has_overdue

            if has_overdue(user):
                blockers.append(
                    "You have marketplace commission overdue; settle it before taking "
                    "another copy live."
                )
        pos = bot.positions.filter(symbol=bot.symbol).first()
        if pos is not None and pos.quantity != 0:
            blockers.append("Close the demo position first (liquidate or wait for an exit).")
        return blockers

    @action(detail=True, methods=["post"])
    def promote(self, request, pk=None):
        """Move a bot that passed every demo check onto the real account (paused)."""
        from bots.graduation import evaluate, promote

        bot = self.get_object()
        if not request.data.get("acknowledge_live_risk"):
            return Response(
                {"detail": "Promotion requires explicit live-risk acknowledgement.",
                 "code": "ack_required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        report = evaluate(bot)
        if not report["eligible"]:
            return Response(
                {"detail": "This bot hasn't passed every demo check yet.",
                 "code": "not_eligible", "checks": report["checks"]},
                status=status.HTTP_409_CONFLICT,
            )
        blockers = self._promotion_blockers(request.user, bot)
        if blockers:
            return Response(
                {"detail": blockers[0], "code": "blocked", "blockers": blockers},
                status=status.HTTP_403_FORBIDDEN,
            )
        promote(bot)
        self._audit(bot, "bot.promote", {"checks": report["passed"]})
        bot.refresh_from_db()
        return Response(BotSerializer(bot, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def demote(self, request, pk=None):
        """Send a live bot back to the demo wallet (must be flat)."""
        from bots.graduation import demote_to_demo

        bot = self.get_object()
        if bot.execution_mode != Bot.ExecutionMode.LIVE:
            return Response({"detail": "Bot is already on the demo wallet."},
                            status=status.HTTP_400_BAD_REQUEST)
        pos = bot.positions.filter(symbol=bot.symbol).first()
        if pos is not None and pos.quantity != 0:
            return Response({"detail": "Liquidate the live position before demoting."},
                            status=status.HTTP_409_CONFLICT)
        demote_to_demo(bot, "Moved back to demo by the user.")
        self._audit(bot, "bot.demote")
        bot.refresh_from_db()
        return Response(BotSerializer(bot, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def pause(self, request, pk=None):
        bot = self.get_object()
        bot.status = Bot.Status.PAUSED
        bot.save(update_fields=["status", "updated_at"])
        self._audit(bot, "bot.pause")
        return Response(BotSerializer(bot, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def stop(self, request, pk=None):
        bot = self.get_object()
        bot.status = Bot.Status.STOPPED
        bot.save(update_fields=["status", "updated_at"])
        self._audit(bot, "bot.stop")
        return Response(BotSerializer(bot, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def liquidate(self, request, pk=None):
        bot = self.get_object()
        self._audit(bot, "bot.liquidate")
        from bots.engine import liquidate_bot_sync

        result = liquidate_bot_sync(bot.id)
        bot.refresh_from_db()
        payload = BotSerializer(bot, context={"request": request}).data
        payload["liquidation"] = result
        if not result.get("ok"):
            return Response(payload, status=status.HTTP_502_BAD_GATEWAY)
        return Response(payload)

    @action(detail=True, methods=["get"])
    def trades(self, request, pk=None):
        bot = self.get_object()
        qs = Trade.objects.filter(bot=bot)[:200]
        return Response(TradeSerializer(qs, many=True).data)

    @action(detail=True, methods=["get"])
    def equity(self, request, pk=None):
        bot = self.get_object()
        qs = EquitySnapshot.objects.filter(bot=bot).order_by("taken_at")[:500]
        return Response(EquitySerializer(qs, many=True).data)

    @action(detail=True, methods=["get"])
    def drift(self, request, pk=None):
        """Shadow vs backtest replay over the same candles (?days=30, max 90)."""
        from bots.drift import DriftUnavailable, build_drift_report
        from brokers.base import BrokerError

        bot = self.get_object()
        try:
            days = int(request.query_params.get("days", 30))
        except (TypeError, ValueError):
            return Response(
                {"detail": "days must be an integer."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            return Response(build_drift_report(bot, days=days))
        except DriftUnavailable as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except BrokerError as exc:
            return Response(
                {"detail": f"Could not load candles: {exc}", "code": "venue_error"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

    @action(detail=True, methods=["get"])
    def analytics(self, request, pk=None):
        """Dashboard metrics for one bot (?range=24h|7d|30d|90d|all)."""
        from bots.analytics import bot_analytics

        bot = self.get_object()
        try:
            return Response(bot_analytics(bot, request.query_params.get("range", "30d")))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["get"])
    def compare(self, request):
        """All of the user's bots side by side, plus tier usage."""
        from bots.analytics import compare_bots

        try:
            return Response(compare_bots(request.user, request.query_params.get("range", "30d")))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def duplicate(self, request, pk=None):
        """New draft bot with the same configuration (always shadow, zero allocation).

        Optional body overrides: name, venue, symbol, interval, strategy_params.
        Copying to another venue keeps the symbol unless one is given; the bot
        serializer rejects a symbol that venue doesn't list.
        """
        source = self.get_object()
        from marketplace.services import strategy_hidden

        if strategy_hidden(source):
            return Response(
                {"detail": "This bot runs a private marketplace strategy. Copy it again from "
                           "the marketplace instead.", "code": "private_strategy"},
                status=status.HTTP_403_FORBIDDEN,
            )
        data = {
            "name": request.data.get("name") or f"{source.name} (copy)"[:128],
            "venue": (request.data.get("venue") or source.venue).lower(),
            "symbol": request.data.get("symbol") or source.symbol,
            "interval": request.data.get("interval") or source.interval,
            "strategy_key": source.strategy_key,
            "strategy_params": request.data.get("strategy_params") or source.strategy_params,
            "max_position_pct": source.max_position_pct,
            "stop_loss_pct": source.stop_loss_pct,
            "take_profit_pct": source.take_profit_pct,
            "max_daily_loss_pct": source.max_daily_loss_pct,
            "max_drawdown_pct": source.max_drawdown_pct,
            "allow_short": source.allow_short,
            "leverage": source.leverage,
            "max_hold_minutes": source.max_hold_minutes,
            "trailing_stop_pct": source.trailing_stop_pct,
            "breakeven_trigger_pct": source.breakeven_trigger_pct,
            "take_profit_ladder": source.take_profit_ladder,
            "news_pause_minutes": source.news_pause_minutes,
            "news_pause_regions": source.news_pause_regions,
            # A copy never inherits live mode
            "execution_mode": Bot.ExecutionMode.SHADOW,
        }
        ser = BotSerializer(data=data, context={"request": request})
        ser.is_valid(raise_exception=True)
        bot = ser.save()
        if source.source_listing_id:
            # A duplicate of a marketplace copy still owes the creator commission.
            bot.source_listing_id = source.source_listing_id
            bot.commission_pct = source.commission_pct
            bot.save(update_fields=["source_listing", "commission_pct"])
        self._audit(bot, "bot.duplicated",
                    {"source_bot_id": str(source.id), "venue": bot.venue})
        return Response(BotSerializer(bot, context={"request": request}).data, status=201)

    @action(detail=True, methods=["get"], url_path="risk-rejections")
    def risk_rejections(self, request, pk=None):
        bot = self.get_object()
        from bots.models import RiskRejection

        rows = RiskRejection.objects.filter(bot=bot)[:50]
        return Response(
            [
                {
                    "id": str(r.id),
                    "reason": r.reason,
                    "detail": r.detail,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]
        )

    @action(detail=True, methods=["get"], url_path="trades/export")
    def trades_export(self, request, pk=None):
        """CSV export of trade history (paid tiers — FR-065)."""
        from billing.enforcement import user_tier

        tier = user_tier(request.user)
        if not tier.export_csv and not settings.DEBUG:
            return Response(
                {"detail": "CSV export requires Trader tier or higher."},
                status=status.HTTP_403_FORBIDDEN,
            )
        bot = self.get_object()
        import csv
        import io

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "executed_at",
                "symbol",
                "side",
                "quantity",
                "price",
                "fee",
                "fee_asset",
                "signal_reason",
                "execution_mode",
                "client_order_id",
            ]
        )
        from marketplace.services import redact_reason, strategy_hidden

        hidden = strategy_hidden(bot)
        for t in Trade.objects.filter(bot=bot).order_by("-executed_at")[:5000]:
            writer.writerow(
                [
                    t.executed_at.isoformat(),
                    t.symbol,
                    t.side,
                    str(t.quantity),
                    str(t.price),
                    str(t.fee),
                    t.fee_asset,
                    redact_reason(t.signal_reason) if hidden else t.signal_reason,
                    t.execution_mode,
                    t.client_order_id,
                ]
            )
        from django.http import HttpResponse

        self._audit(bot, "bot.trades_export", {"rows": Trade.objects.filter(bot=bot).count()})
        resp = HttpResponse(buf.getvalue(), content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="trades-{bot.id}.csv"'
        return resp

    @action(detail=True, methods=["post"])
    def reconcile(self, request, pk=None):
        """Compare local position to venue balances (LIVE only)."""
        bot = self.get_object()
        from bots.reconciliation import reconcile_bot

        report = reconcile_bot(bot)
        self._audit(bot, "bot.reconcile", report)
        return Response(report)

    @action(detail=True, methods=["post"])
    def tick(self, request, pk=None):
        """Manual tick for debugging / immediate evaluation (auth required)."""
        bot = self.get_object()
        if bot.status != Bot.Status.RUNNING:
            return Response(
                {"detail": "Bot must be running to tick."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from bots.engine import run_tick_sync

        result = run_tick_sync(bot.id)
        bot.refresh_from_db()
        return Response(
            {
                "tick": result,
                "bot": BotSerializer(bot, context={"request": request}).data,
            }
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def presets_list(request):
    """The five default indicator configurations (bots/presets.py)."""
    from bots.presets import list_presets

    return Response(list_presets())


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def strategies_list(request):
    return Response(list_strategies())


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def markets_list(request):
    """Markets for a venue: the curated "Popular" list plus a search over the
    venue's full market list (brokers.VenueMarket).

    Query: venue, q (search symbol/name), category, limit (≤200).
    Without q/category: ``markets`` is the popular list. With them: matches
    from the full list (popular first), ``total`` = all matches.

    ``full`` describes the full list: status ok | syncing | needs_key |
    unsupported | failed, count, synced_at, detail, refreshable.
    ``available`` on a row is True/False when the venue's list is known, else None.
    """
    from brokers.market_sync import PUBLIC_VENUES, USER_VENUES
    from brokers.markets import (
        CATALOGUE,
        LEVERAGE_VENUES,
        MAX_LEVERAGE,
        SHORT_VENUES,
        VENUE_LABELS,
        markets_for,
    )
    from brokers.models import MarketSync, VenueMarket

    venue = request.query_params.get("venue", "paper")
    if venue not in CATALOGUE:
        return Response(
            {"detail": f"Unknown venue '{venue}'.", "venues": sorted(CATALOGUE)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    q = (request.query_params.get("q") or "").strip()[:40]
    category = (request.query_params.get("category") or "").strip()[:48]
    try:
        limit = max(1, min(200, int(request.query_params.get("limit") or 100)))
    except ValueError:
        limit = 100

    owner = request.user if venue in USER_VENUES else None
    full_qs = VenueMarket.objects.filter(venue=venue, owner=owner)
    sync = MarketSync.objects.filter(venue=venue, owner=owner).first()
    has_full = bool(sync and sync.ok and sync.count)

    if venue in PUBLIC_VENUES:
        if not has_full:
            _kick_public_sync(venue)
            full_status = "failed" if sync and not sync.ok else "syncing"
        else:
            full_status = "ok"
    elif venue in USER_VENUES:
        from accounts.models import VenueCredential

        has_key = VenueCredential.objects.filter(user=request.user, venue=venue).exists()
        full_status = ("ok" if has_full else "failed" if sync and not sync.ok
                       else "syncing" if has_key else "needs_key")
    else:
        full_status = "unsupported"

    curated = markets_for(venue)
    curated_symbols = {m.symbol for m in curated}
    if has_full:
        listed = set(full_qs.values_list("symbol", flat=True))
        if venue == "metatrader":
            # curated MetaTrader rows map to broker names (US30, USOIL …)
            raw = set(full_qs.values_list("venue_symbol", flat=True))
            listed |= {m.symbol for m in curated
                       if (m.venue_symbol or m.symbol.replace("/", "")) in raw}
    else:
        listed = _venue_listed_symbols(venue)

    def popular_row(m):
        row = m.as_dict()
        row["popular"] = True
        row["available"] = None if listed is None else m.symbol in listed
        return row

    if not q and not category:
        rows = [popular_row(m) for m in curated]
        total = len(rows)
    else:
        from django.db.models import Q

        qn = q.upper().replace(" ", "")
        def matches(m):
            if category and m.category != category:
                return False
            if not q:
                return True
            return (qn in m.symbol.replace("/", "") or q.lower() in m.name.lower()
                    or q.lower() in m.category.lower())
        rows = [popular_row(m) for m in curated if matches(m)]
        qs = full_qs.exclude(symbol__in=curated_symbols)
        if category:
            qs = qs.filter(category=category)
        if q:
            qs = qs.filter(Q(symbol__icontains=q.replace(" ", "")) | Q(base__iexact=qn)
                           | Q(name__icontains=q) | Q(venue_symbol__icontains=qn))
        total = len(rows) + qs.count()
        # Exact base matches first, then shorter symbols
        found = sorted(qs[:2000], key=lambda m: (m.base != qn, not m.symbol.startswith(qn),
                                                  len(m.symbol), m.symbol))
        for m in found[: max(0, limit - len(rows))]:
            row = m.as_dict()
            row["popular"] = False
            row["available"] = True
            rows.append(row)
        rows = rows[:limit]

    from django.db.models import Count

    categories = []
    if has_full:
        cats = dict(full_qs.values_list("category").annotate(n=Count("id")))
        for m in curated:  # popular rows may use their own categories
            cats.setdefault(m.category, 0)
        categories = [{"name": k, "count": v} for k, v in
                      sorted(cats.items(), key=lambda kv: (-kv[1], kv[0])) if k]
    return Response(
        {
            "venue": venue,
            "label": VENUE_LABELS.get(venue, venue),
            "checked": listed is not None,
            "supports_short": venue in SHORT_VENUES,
            "max_leverage": MAX_LEVERAGE if venue in LEVERAGE_VENUES else 1,
            "markets": rows,
            "total": total,
            "categories": categories,
            "full": {
                "status": full_status,
                "count": sync.count if has_full else 0,
                "synced_at": sync.synced_at if sync else None,
                "detail": sync.detail if sync else "",
                "refreshable": venue in USER_VENUES or venue in PUBLIC_VENUES,
            },
            "venues": [{"key": k, "label": VENUE_LABELS.get(k, k)} for k in CATALOGUE],
        }
    )


def _kick_public_sync(venue: str) -> None:
    """Start a background refresh of a public venue's list (at most every 10 min)."""
    from django.core.cache import cache

    if not cache.add(f"market-sync-kick:{venue}", 1, 600):
        return
    from bots.tasks import sync_markets_task

    try:
        sync_markets_task.delay(venue)
    except Exception:  # broker down: the daily task will catch up
        cache.delete(f"market-sync-kick:{venue}")


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def markets_sync(request):
    """Refresh a venue's full list now. MetaTrader/Alpaca use the caller's key;
    public venues refresh in the background (at most every 10 minutes)."""
    from brokers.market_sync import PUBLIC_VENUES, USER_VENUES, SyncError, sync_for_user

    venue = str(request.data.get("venue") or "").lower()
    if venue in USER_VENUES:
        from django.core.cache import cache

        if not cache.add(f"market-sync-user:{request.user.id}:{venue}", 1, 60):
            return Response({"detail": "Refreshed less than a minute ago."},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        try:
            return Response(sync_for_user(request.user, venue))
        except SyncError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if venue in PUBLIC_VENUES:
        _kick_public_sync(venue)
        return Response({"detail": "Refreshing in the background."},
                        status=status.HTTP_202_ACCEPTED)
    return Response({"detail": "This venue has no full market list."},
                    status=status.HTTP_400_BAD_REQUEST)


def _venue_listed_symbols(venue: str) -> set[str] | None:
    """Symbols the venue currently lists, or None if unknown. Cached 1h."""
    from django.core.cache import cache

    from brokers.markets import markets_for

    if venue == "paper":
        return {m.symbol for m in markets_for("paper")}
    if venue not in ("binance", "binance_futures", "luno"):
        return None
    key = f"venue-listed:{venue}:{getattr(settings, 'BINANCE_TESTNET', True)}"
    cached = cache.get(key)
    if cached is not None:
        return set(cached)
    try:
        listed = _fetch_listed(venue)
    except Exception:  # venue down or blocked: don't fail the picker
        return None
    cache.set(key, sorted(listed), 3600)
    return listed


def _fetch_listed(venue: str) -> set[str]:
    import asyncio

    import httpx

    if venue in ("binance", "binance_futures"):
        from brokers.binance import ShadowBinanceAdapter, ShadowBinanceFuturesAdapter

        adapter = (ShadowBinanceFuturesAdapter() if venue == "binance_futures"
                   else ShadowBinanceAdapter())

        async def run():
            try:
                return {s.symbol for s in await adapter.get_symbols()}
            finally:
                aclose = getattr(adapter, "aclose", None)
                if callable(aclose):
                    await aclose()

        return asyncio.run(run())

    # Luno: public tickers list every pair, e.g. {"pair": "XBTZAR"}
    resp = httpx.get("https://api.luno.com/api/1/tickers", timeout=10)
    resp.raise_for_status()
    out = set()
    for t in resp.json().get("tickers", []):
        pair = t.get("pair", "")
        if pair.endswith("ZAR"):
            base = pair[:-3]
            out.add(f"{'BTC' if base == 'XBT' else base}/ZAR")
    return out


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@metered("backtest")
def backtest_start(request):
    """
    Run a strategy over historical/synthetic candles.
    Sync in DEBUG/eager mode; Celery task otherwise.
    """
    from decimal import Decimal, InvalidOperation

    from bots.tasks import run_backtest_task

    data = request.data
    strategy_key = data.get("strategy_key")
    if not strategy_key:
        return Response(
            {"detail": "strategy_key is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        allocation = Decimal(str(data.get("allocation", "10000")))
        max_position_pct = Decimal(str(data.get("max_position_pct", "25")))
        stop_loss = data.get("stop_loss_pct")
        take_profit = data.get("take_profit_pct")
        stop_loss_pct = Decimal(str(stop_loss)) if stop_loss is not None else Decimal("5")
        take_profit_pct = Decimal(str(take_profit)) if take_profit is not None else None
    except (InvalidOperation, TypeError):
        return Response(
            {"detail": "Invalid numeric field."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        from bots.exits import clean_ladder

        clean_ladder(data.get("take_profit_ladder"))
        for f in ("trailing_stop_pct", "breakeven_trigger_pct"):
            if data.get(f) not in (None, "") and Decimal(str(data[f])) <= 0:
                raise ValueError(f"{f} must be positive.")
    except (ValueError, InvalidOperation) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    payload = {
        "strategy_key": strategy_key,
        "strategy_params": data.get("strategy_params") or {},
        "symbol": data.get("symbol", "BTC/USDT"),
        "interval": data.get("interval", "1h"),
        "venue": data.get("venue", "binance"),
        "allow_short": bool(data.get("allow_short", False)),
        "max_hold_minutes": data.get("max_hold_minutes"),
        "owner_id": str(request.user.id),
        "leverage": str(data.get("leverage", "1")),
        "allocation": str(allocation),
        "max_position_pct": str(max_position_pct),
        "stop_loss_pct": str(stop_loss_pct) if stop_loss_pct is not None else None,
        "take_profit_pct": str(take_profit_pct) if take_profit_pct is not None else None,
        "use_synthetic": bool(data.get("use_synthetic", True)),
        "bars": int(data.get("bars", 500)),
        "trailing_stop_pct": data.get("trailing_stop_pct"),
        "breakeven_trigger_pct": data.get("breakeven_trigger_pct"),
        "take_profit_ladder": data.get("take_profit_ladder"),
        "from": data.get("from"),
        "to": data.get("to"),
    }

    from django.conf import settings

    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False) or settings.DEBUG:
        result = run_backtest_task(payload)
        return Response(result, status=status.HTTP_200_OK)

    async_result = run_backtest_task.delay(payload)
    return Response({"task_id": async_result.id, "status": "pending"}, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def backtest_status(request, task_id: str):
    from celery.result import AsyncResult

    result = AsyncResult(task_id)
    if result.state == "PENDING":
        return Response({"status": "pending", "task_id": task_id})
    if result.state == "FAILURE":
        return Response(
            {"status": "failed", "detail": str(result.result)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    if result.ready():
        data = result.result
        if isinstance(data, dict):
            data = {**data, "status": "complete"}
            return Response(data)
    return Response({"status": result.state.lower(), "task_id": task_id})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@metered("grid")
def backtest_grid(request):
    """Parameter grid comparison with mandatory overfitting warning (E6-03)."""
    from decimal import Decimal, InvalidOperation

    from bots.backtest import generate_synthetic_candles, run_param_grid

    data = request.data
    strategy_key = data.get("strategy_key")
    grid = data.get("grid") or {}
    if not strategy_key or not isinstance(grid, dict) or not grid:
        return Response(
            {"detail": "strategy_key and grid are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        allocation = Decimal(str(data.get("allocation", "10000")))
    except (InvalidOperation, TypeError):
        return Response(
            {"detail": "Invalid allocation."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from brokers.markets import synthetic_seed, synthetic_start_price

    grid_symbol = data.get("symbol", "BTC/USDT")
    candles = generate_synthetic_candles(
        n=int(data.get("bars", 200)),
        start_price=synthetic_start_price(grid_symbol),
        seed=synthetic_seed(grid_symbol),
    )
    try:
        result = run_param_grid(
            strategy_key=strategy_key,
            base_params=data.get("strategy_params") or {},
            grid=grid,
            symbol=data.get("symbol", "BTC/USDT"),
            candles=candles,
            allocation=allocation,
            max_combinations=int(data.get("max_combinations", 40)),
        )
    except Exception as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(result)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@metered("walk_forward")
def backtest_walk_forward(request):
    """
    Walk-forward validation: choose params in-sample, run them out-of-sample,
    fold by fold. Sync in DEBUG/eager mode; Celery task otherwise.
    """
    from decimal import Decimal, InvalidOperation

    from bots.strategies import get_strategy
    from bots.tasks import run_walk_forward_task
    from bots.walkforward import MAX_COMBINATIONS, OBJECTIVES, fold_bounds

    data = request.data
    strategy_key = data.get("strategy_key")
    grid = data.get("grid") or {}
    try:
        get_strategy(strategy_key or "")
        if not isinstance(grid, dict) or not all(
            isinstance(v, list) and v for v in grid.values()
        ):
            raise ValueError("grid must map parameter names to non-empty lists")
        folds = int(data.get("folds", 4))
        bars = int(data.get("bars", 600))
        if not 100 <= bars <= 5000:
            raise ValueError("bars must be between 100 and 5000")
        in_sample_pct = Decimal(str(data.get("in_sample_pct", "70")))
        allocation = Decimal(str(data.get("allocation", "10000")))
        objective = data.get("objective", "total_return")
        if objective not in OBJECTIVES:
            raise ValueError(f"objective must be one of {sorted(OBJECTIVES)}")
        fold_bounds(bars, folds, in_sample_pct, bool(data.get("anchored", False)))
    except (ValueError, TypeError, InvalidOperation) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    payload = {
        "strategy_key": strategy_key,
        "strategy_params": data.get("strategy_params") or {},
        "grid": grid,
        "symbol": data.get("symbol", "BTC/USDT"),
        "interval": data.get("interval", "1h"),
        "venue": data.get("venue", "binance"),
        "allow_short": bool(data.get("allow_short", False)),
        "max_hold_minutes": data.get("max_hold_minutes"),
        "owner_id": str(request.user.id),
        "leverage": str(data.get("leverage", "1")),
        "use_synthetic": bool(data.get("use_synthetic", True)),
        "bars": bars,
        "allocation": str(allocation),
        "folds": folds,
        "in_sample_pct": str(in_sample_pct),
        "anchored": bool(data.get("anchored", False)),
        "objective": objective,
        "max_position_pct": str(data.get("max_position_pct", "25")),
        "stop_loss_pct": data.get("stop_loss_pct"),
        "take_profit_pct": data.get("take_profit_pct"),
        "max_combinations": MAX_COMBINATIONS,
    }

    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False) or settings.DEBUG:
        try:
            return Response(run_walk_forward_task(payload))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    async_result = run_walk_forward_task.delay(payload)
    return Response(
        {"task_id": async_result.id, "status": "pending"}, status=status.HTTP_202_ACCEPTED
    )


# --------------------------------------------------------------- risk guard
_GUARD_FIELDS = ("enabled", "scope", "daily_loss_limit_pct", "daily_loss_limit_usd",
                 "max_exposure_usd", "max_running_bots", "on_trip")


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def risk_guard(request):
    """Account-wide limits across all of the user's bots."""
    from decimal import Decimal as _D
    from decimal import InvalidOperation

    from bots.guard import guard_for, status_payload
    from bots.models import AccountRiskGuard

    guard = guard_for(request.user)
    if request.method == "PATCH":
        data = request.data
        errors: dict[str, str] = {}
        changed = []
        for field in _GUARD_FIELDS:
            if field not in data:
                continue
            raw = data[field]
            if field == "enabled":
                setattr(guard, field, bool(raw))
            elif field == "scope":
                if raw not in AccountRiskGuard.Scope.values:
                    errors[field] = "Use 'live' or 'all'."
                    continue
                guard.scope = raw
            elif field == "on_trip":
                if raw not in AccountRiskGuard.OnTrip.values:
                    errors[field] = "Use 'block_entries' or 'flatten'."
                    continue
                guard.on_trip = raw
            elif field == "max_running_bots":
                if raw in (None, ""):
                    guard.max_running_bots = None
                else:
                    try:
                        n = int(raw)
                    except (TypeError, ValueError):
                        errors[field] = "Whole number."
                        continue
                    if n < 1 or n > 1000:
                        errors[field] = "Between 1 and 1000."
                        continue
                    guard.max_running_bots = n
            else:
                if raw in (None, ""):
                    setattr(guard, field, None)
                else:
                    try:
                        val = _D(str(raw))
                    except (InvalidOperation, ValueError):
                        errors[field] = "Number."
                        continue
                    hi = _D("100") if field == "daily_loss_limit_pct" else _D("1000000000")
                    if not val.is_finite() or val <= 0 or val > hi:
                        errors[field] = f"Between 0 and {hi}."
                        continue
                    setattr(guard, field, val.quantize(_D("0.01")))
            changed.append(field)
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        if changed:
            guard.save()
            ControlAuditLog.objects.create(
                user=request.user, action="risk_guard.update",
                detail={f: str(getattr(guard, f)) for f in changed},
            )
    return Response(status_payload(guard))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def risk_guard_release(request):
    from bots.guard import release, status_payload

    guard = release(request.user)
    ControlAuditLog.objects.create(user=request.user, action="kill_switch.release", detail={})
    return Response(status_payload(guard))


# --------------------------------------------------------------- strategy builder
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def rules_catalogue(request):
    """Indicators, comparisons and limits for the no-code builder."""
    from bots import rules as R

    return Response({
        "indicators": [
            {"key": k, "label": v["label"],
             "params": [{"name": p, "default": d, "min": lo, "max": hi,
                         "integer": isinstance(d, int)}
                        for p, (d, lo, hi) in v["params"].items()]}
            for k, v in R.INDICATORS.items()
        ],
        "ops": [
            {"key": ">", "label": "is above"}, {"key": "<", "label": "is below"},
            {"key": ">=", "label": "is at or above"}, {"key": "<=", "label": "is at or below"},
            {"key": "crosses_above", "label": "crosses above"},
            {"key": "crosses_below", "label": "crosses below"},
            {"key": "rising", "label": "is rising for"},
            {"key": "falling", "label": "is falling for"},
        ],
        "sections": list(R.SECTIONS),
        "limits": {"max_conditions": R.MAX_CONDITIONS, "max_depth": R.MAX_DEPTH,
                   "max_period": R.MAX_PERIOD, "max_offset": R.MAX_OFFSET},
        "templates": RULE_TEMPLATES,
    })


RULE_TEMPLATES = [
    {
        "name": "Golden cross with RSI filter",
        "rules": {
            "long_entry": {"all": [
                {"left": {"ind": "ema", "period": 50}, "op": "crosses_above",
                 "right": {"ind": "ema", "period": 200}},
                {"left": {"ind": "rsi", "period": 14}, "op": "<", "right": {"value": 70}},
            ]},
            "long_exit": {"any": [
                {"left": {"ind": "ema", "period": 50}, "op": "crosses_below",
                 "right": {"ind": "ema", "period": 200}},
            ]},
        },
    },
    {
        "name": "MACD momentum",
        "rules": {
            "long_entry": {"all": [
                {"left": {"ind": "macd", "fast": 12, "slow": 26}, "op": "crosses_above",
                 "right": {"ind": "macd_signal", "fast": 12, "slow": 26, "signal": 9}},
                {"left": {"ind": "close"}, "op": ">", "right": {"ind": "sma", "period": 100}},
            ]},
            "long_exit": {"any": [
                {"left": {"ind": "macd", "fast": 12, "slow": 26}, "op": "crosses_below",
                 "right": {"ind": "macd_signal", "fast": 12, "slow": 26, "signal": 9}},
            ]},
        },
    },
    {
        "name": "20-bar breakout (long and short)",
        "rules": {
            "long_entry": {"all": [
                {"left": {"ind": "close"}, "op": ">",
                 "right": {"ind": "highest", "period": 20, "offset": 1}},
            ]},
            "long_exit": {"all": [
                {"left": {"ind": "close"}, "op": "<",
                 "right": {"ind": "lowest", "period": 10, "offset": 1}},
            ]},
            "short_entry": {"all": [
                {"left": {"ind": "close"}, "op": "<",
                 "right": {"ind": "lowest", "period": 20, "offset": 1}},
            ]},
            "short_exit": {"all": [
                {"left": {"ind": "close"}, "op": ">",
                 "right": {"ind": "highest", "period": 10, "offset": 1}},
            ]},
        },
    },
]


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def rules_validate(request):
    """Check a rule set and return it cleaned, with a plain-English summary."""
    from bots import rules as R

    try:
        clean = R.validate_rules(request.data.get("rules"))
    except R.RuleError as exc:
        return Response({"valid": False, "detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"valid": True, "rules": clean, "explain": R.explain(clean),
                     "lookback": R.lookback(clean)})


class CustomStrategyViewSet(viewsets.ModelViewSet):
    """Saved no-code strategies (list/create/retrieve/update/delete)."""

    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        from bots.models import CustomStrategy

        return CustomStrategy.objects.filter(owner=self.request.user)

    def get_serializer_class(self):
        from bots.serializers import CustomStrategySerializer

        return CustomStrategySerializer

    def perform_create(self, serializer):
        from bots.models import CustomStrategy

        if CustomStrategy.objects.filter(owner=self.request.user).count() >= 50:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"detail": "You can save up to 50 strategies."})
        serializer.save(owner=self.request.user)



@api_view(["POST"])
@permission_classes([IsAuthenticated])
@metered("optimize")
def backtest_optimize(request):
    """Search parameters and test the winner for overfitting (bots/optimizer.py)."""
    from decimal import Decimal, InvalidOperation

    from bots.optimizer import MAX_TRIALS, OBJECTIVES
    from bots.strategies import get_strategy
    from bots.tasks import run_optimize_task

    data = request.data
    try:
        strategy_key = str(data.get("strategy_key") or "")
        get_strategy(strategy_key)
        bars = int(data.get("bars", 1000))
        trials = int(data.get("trials", 60))
        if not 200 <= bars <= 3000:
            raise ValueError("bars must be between 200 and 3000")
        if not 5 <= trials <= MAX_TRIALS:
            raise ValueError(f"trials must be between 5 and {MAX_TRIALS}")
        objective = data.get("objective", "total_return")
        if objective not in OBJECTIVES:
            raise ValueError(f"objective must be one of {', '.join(OBJECTIVES)}")
        search = data.get("search") or None
        if search is not None and not isinstance(search, dict):
            raise ValueError("search must map parameter names to ranges")
        for f in ("allocation", "max_drawdown_pct", "stop_loss_pct", "take_profit_pct"):
            if data.get(f) not in (None, ""):
                Decimal(str(data[f]))
    except (ValueError, TypeError, InvalidOperation) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    payload = {
        "strategy_key": strategy_key,
        "strategy_params": data.get("strategy_params") or {},
        "search": search,
        "include_risk": bool(data.get("include_risk", False)),
        "objective": objective,
        "trials": trials,
        "min_trades": int(data.get("min_trades", 10) or 0),
        "max_drawdown_pct": data.get("max_drawdown_pct"),
        "symbol": data.get("symbol", "BTC/USDT"),
        "interval": data.get("interval", "1h"),
        "venue": data.get("venue", "binance"),
        "allow_short": bool(data.get("allow_short", False)),
        "max_hold_minutes": data.get("max_hold_minutes"),
        "leverage": str(data.get("leverage", "1")),
        "owner_id": str(request.user.id),
        "use_synthetic": bool(data.get("use_synthetic", True)),
        "bars": bars,
        "allocation": str(data.get("allocation", "10000")),
        "max_position_pct": str(data.get("max_position_pct", "25")),
        "stop_loss_pct": data.get("stop_loss_pct", "5"),
        "take_profit_pct": data.get("take_profit_pct"),
        "trailing_stop_pct": data.get("trailing_stop_pct"),
        "breakeven_trigger_pct": data.get("breakeven_trigger_pct"),
        "take_profit_ladder": data.get("take_profit_ladder"),
        "folds": int(data.get("folds", 4)),
    }
    from bots.optimizer import OptimizeError

    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False) or settings.DEBUG:
        try:
            return Response(run_optimize_task(payload))
        except OptimizeError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    async_result = run_optimize_task.delay(payload)
    return Response({"task_id": async_result.id, "status": "pending"},
                    status=status.HTTP_202_ACCEPTED)



@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([])
def tradingview_hook(request, token):
    """Public TradingView webhook. Answers fast; the order runs right after."""
    from bots.tasks import execute_webhook_signal
    from bots.webhooks import WebhookError, receive

    ip = request.META.get("REMOTE_ADDR", "")
    try:
        sig = receive(token, request.body, request.content_type or "", ip)
    except WebhookError as exc:
        return Response({"ok": False, "detail": str(exc), "code": exc.code}, status=exc.status)
    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False) or settings.DEBUG:
        from bots.engine import run_signal_sync

        out = run_signal_sync(sig.id)
        return Response({"ok": True, "signal_id": str(sig.id), "status": out.get("status"),
                         "detail": out.get("detail")})
    execute_webhook_signal.delay(str(sig.id))
    return Response({"ok": True, "signal_id": str(sig.id), "status": "queued"},
                    status=status.HTTP_202_ACCEPTED)
