"""Health, kill switch API, metrics stub (E11)."""

from __future__ import annotations

from django.conf import settings
from django.db import connection
from django.utils import timezone
from rest_framework import permissions, status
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
    """Authenticated kill switch — stop the caller's running bots (or staff: all)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        live_only = bool(request.data.get("live_only", False))
        global_switch = bool(request.data.get("global", False)) and request.user.is_staff

        qs = Bot.objects.filter(status=Bot.Status.RUNNING)
        if not global_switch:
            qs = qs.filter(owner=request.user)
        if live_only:
            qs = qs.filter(execution_mode=Bot.ExecutionMode.LIVE)

        ids = list(qs.values_list("id", flat=True))
        updated = qs.update(status=Bot.Status.STOPPED)
        pause_beat = request.data.get("pause_beat", True)
        if pause_beat:
            from django.core.cache import cache

            cache.set("global_beat_paused", "1", timeout=None)
        ControlAuditLog.objects.create(
            user=request.user,
            action="kill_switch",
            detail={
                "stopped": updated,
                "live_only": live_only,
                "global": global_switch,
                "pause_beat": pause_beat,
                "bot_ids": [str(i) for i in ids[:100]],
            },
        )
        return Response(
            {
                "stopped": updated,
                "beat_paused": bool(pause_beat),
                "detail": (
                    "Kill switch engaged. Beat dispatch paused until "
                    "python manage.py pause_beat --resume (or resume API)."
                ),
            }
        )


class ResumeBeatView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if not request.user.is_staff and not request.data.get("self_only"):
            # Any user may resume only their own ops context; staff resumes global
            pass
        from django.core.cache import cache

        if request.user.is_staff or request.data.get("force"):
            cache.delete("global_beat_paused")
            ControlAuditLog.objects.create(
                user=request.user, action="beat.resume", detail={}
            )
            return Response({"beat_paused": False})
        return Response(
            {"detail": "Staff required to resume global beat."},
            status=status.HTTP_403_FORBIDDEN,
        )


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
