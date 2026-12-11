"""Health, kill switch API, metrics stub (E11)."""

from __future__ import annotations

from django.conf import settings
from django.db import connection
from django.utils import timezone
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ControlAuditLog
from bots.models import Bot


class HealthView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    def get(self, request):
        db_ok = True
        try:
            connection.ensure_connection()
        except Exception:
            db_ok = False
        return Response(
            {
                "status": "ok" if db_ok else "degraded",
                "time": timezone.now().isoformat(),
                "live_trading_enabled": getattr(settings, "LIVE_TRADING_ENABLED", False),
                "demo_cash_enabled": _demo_cash_enabled(),
                "legal_live_approved": getattr(settings, "LEGAL_LIVE_APPROVED", False),
                "billing_enabled": getattr(settings, "BILLING_ENABLED", False),
                "database": "up" if db_ok else "down",
            },
            status=200 if db_ok else 503,
        )


class DemoStatusView(APIView):
    """Partner demo readiness — public signals + optional user checklist."""

    permission_classes = [permissions.AllowAny]
    # JWT optional: unauthenticated still gets platform signals

    def get(self, request):
        from ops.demo import demo_status, user_checklist_progress

        payload = demo_status()
        if getattr(request.user, "is_authenticated", False):
            payload["checklist_progress"] = user_checklist_progress(request.user)
        return Response(payload)


class KillSwitchView(APIView):
    """Stop the caller's bots and lock entries/starts until they release it.

    Staff may pass {"global": true} to stop every bot on the server and pause
    beat dispatch; a regular user's kill switch never affects anyone else.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        live_only = bool(request.data.get("live_only", False))
        flatten = bool(request.data.get("flatten", False))
        global_switch = bool(request.data.get("global", False)) and request.user.is_staff

        if not global_switch:
            from bots.guard import engage_kill_switch

            out = engage_kill_switch(request.user, flatten=flatten, live_only=live_only)
            ControlAuditLog.objects.create(
                user=request.user, action="kill_switch",
                detail={"stopped": out["stopped"], "flattened": len(out["flattened"]),
                        "live_only": live_only, "global": False},
            )
            return Response({
                "stopped": out["stopped"],
                "flattened": len(out["flattened"]),
                "beat_paused": False,
                "detail": "Kill switch on: your bots are stopped and can't start or enter "
                          "trades until you release it (Settings → Risk guard).",
            })

        qs = Bot.objects.filter(status=Bot.Status.RUNNING)
        if live_only:
            qs = qs.filter(execution_mode=Bot.ExecutionMode.LIVE)
        ids = list(qs.values_list("id", flat=True))
        updated = qs.update(status=Bot.Status.STOPPED)
        pause_beat = bool(request.data.get("pause_beat", True))
        if pause_beat:
            from django.core.cache import cache

            cache.set("global_beat_paused", "1", timeout=None)
        ControlAuditLog.objects.create(
            user=request.user,
            action="kill_switch",
            detail={"stopped": updated, "live_only": live_only, "global": True,
                    "pause_beat": pause_beat, "bot_ids": [str(i) for i in ids[:100]]},
        )
        return Response({
            "stopped": updated,
            "beat_paused": pause_beat,
            "detail": "Global kill switch engaged. Beat dispatch paused until "
                      "python manage.py pause_beat --resume (or the resume API).",
        })


class ResumeBeatView(APIView):
    """Staff only: resume global beat dispatch after a global kill switch."""

    permission_classes = [permissions.IsAdminUser]

    def post(self, request):
        from django.core.cache import cache

        cache.delete("global_beat_paused")
        ControlAuditLog.objects.create(user=request.user, action="beat.resume", detail={})
        return Response({"beat_paused": False})


class MetricsView(APIView):
    """Lightweight operator metrics (expand to Prometheus later)."""

    permission_classes = [permissions.IsAdminUser]

    def get(self, request):
        return Response(
            {
                "bots_running": Bot.objects.filter(status=Bot.Status.RUNNING).count(),
                "bots_live_running": Bot.objects.filter(
                    status=Bot.Status.RUNNING,
                    execution_mode=Bot.ExecutionMode.LIVE,
                ).count(),
                "bots_error": Bot.objects.filter(status=Bot.Status.ERROR).count(),
            }
        )


def _demo_cash_enabled() -> bool:
    try:
        from wallet.demo_cash import blocked_reason

        return blocked_reason() is None
    except Exception:  # health must never fail on this
        return False
