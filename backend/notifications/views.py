from __future__ import annotations

import hmac

from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from notifications.models import Kind, Notification
from notifications.serializers import NotificationSerializer, PreferenceSerializer
from notifications.services import handle_telegram_update, notify, prefs_for, start_telegram_link


class TestThrottle(UserRateThrottle):
    rate = "10/hour"


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def inbox(request):
    qs = Notification.objects.filter(user=request.user)
    if request.query_params.get("unread") in ("1", "true"):
        qs = qs.filter(read_at__isnull=True)
    kind = request.query_params.get("kind")
    if kind:
        qs = qs.filter(kind=kind)
    return Response({
        "unread": Notification.objects.filter(user=request.user, read_at__isnull=True).count(),
        "results": NotificationSerializer(qs[:100], many=True).data,
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def mark_read(request):
    qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
    ids = request.data.get("ids")
    if ids:
        qs = qs.filter(id__in=ids)
    n = qs.update(read_at=timezone.now())
    return Response({"marked": n})


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def preferences(request):
    prefs = prefs_for(request.user)
    if request.method == "GET":
        return Response(PreferenceSerializer(prefs).data)
    ser = PreferenceSerializer(prefs, data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    ser.save()
    return Response(PreferenceSerializer(prefs).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def telegram_link(request):
    return Response(start_telegram_link(request.user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def telegram_unlink(request):
    prefs = prefs_for(request.user)
    prefs.telegram_chat_id = ""
    prefs.telegram_enabled = False
    prefs.save(update_fields=["telegram_chat_id", "telegram_enabled", "updated_at"])
    return Response(PreferenceSerializer(prefs).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([TestThrottle])
def send_test(request):
    n = notify(request.user, Kind.SYSTEM, "Test alert",
               "If you can read this, alerts are working.")
    return Response(NotificationSerializer(n).data if n else {}, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def telegram_webhook(request, secret):
    expected = getattr(settings, "TELEGRAM_WEBHOOK_SECRET", "") or ""
    if not expected or not hmac.compare_digest(secret, expected):
        return Response(status=status.HTTP_404_NOT_FOUND)
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if header and not hmac.compare_digest(header, expected):
        return Response(status=status.HTTP_404_NOT_FOUND)
    handle_telegram_update(request.data if isinstance(request.data, dict) else {})
    return Response({"ok": True})


@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
def push_device(request):
    """POST {token, platform, label} registers this device; DELETE {token} removes it."""
    from notifications.models import PushDevice
    from notifications.push import configured

    token = str(request.data.get("token") or "").strip()
    if not token or len(token) > 512:
        return Response({"detail": "token is required."}, status=status.HTTP_400_BAD_REQUEST)
    if request.method == "DELETE":
        PushDevice.objects.filter(user=request.user, token=token).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    platform = request.data.get("platform", "android")
    if platform not in PushDevice.Platform.values:
        return Response({"detail": "platform must be android, ios or web."},
                        status=status.HTTP_400_BAD_REQUEST)
    # A token belongs to one install: if another account had it, move it here.
    dev, _ = PushDevice.objects.update_or_create(
        token=token, defaults={"user": request.user, "platform": platform,
                               "label": str(request.data.get("label") or "")[:80]})
    if request.user.push_devices.count() > 10:  # keep the 10 most recent installs
        stale = list(request.user.push_devices.order_by("-last_seen_at")
                     .values_list("id", flat=True)[10:])
        request.user.push_devices.filter(id__in=stale).delete()
    return Response({"registered": True, "server_configured": configured()},
                    status=status.HTTP_201_CREATED)
