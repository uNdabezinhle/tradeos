"""notify(): write the inbox row, push it over the WebSocket, queue delivery."""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from typing import Any

import httpx
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from notifications.models import Kind, Notification, NotificationPreference

logger = logging.getLogger("notifications")
DEDUPE_WINDOW = timedelta(minutes=30)


def prefs_for(user) -> NotificationPreference:
    prefs, _ = NotificationPreference.objects.get_or_create(user=user)
    return prefs


def notify(user, kind: str, title: str, body: str = "", *, data: dict | None = None,
           dedupe_key: str = "") -> Notification | None:
    """Record and deliver a notification. Never raises: alerts must not break
    trading paths."""
    try:
        if dedupe_key and Notification.objects.filter(
            user=user, dedupe_key=dedupe_key, created_at__gte=timezone.now() - DEDUPE_WINDOW,
        ).exists():
            return None
        n = Notification.objects.create(user=user, kind=kind, title=title[:140],
                                        body=body[:1000], data=data or {},
                                        dedupe_key=dedupe_key[:128])
    except Exception:
        logger.exception("notify failed")
        return None
    _push_ws(n)
    transaction.on_commit(lambda: _queue(n.id))
    return n


def _queue(notification_id) -> None:
    from notifications.tasks import deliver

    if (getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False) or settings.DEBUG
            or getattr(settings, "TESTING", False)):
        deliver_now(str(notification_id))
        return
    try:
        deliver.delay(str(notification_id))
    except Exception:  # broker down: deliver inline rather than lose it
        logger.warning("Celery unavailable; delivering inline", exc_info=True)
        deliver_now(str(notification_id))


def _push_ws(n: Notification) -> None:
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        if layer is None:
            return
        async_to_sync(layer.group_send)(f"user_{n.user_id}", {
            "type": "notification.new", "id": str(n.id), "kind": n.kind,
            "title": n.title, "body": n.body[:300],
            "ts": int(n.created_at.timestamp()),
        })
    except Exception:
        logger.debug("WS notification skipped", exc_info=True)


def deliver_now(notification_id: str) -> dict[str, str]:
    n = Notification.objects.select_related("user").filter(pk=notification_id).first()
    if n is None:
        return {}
    prefs = prefs_for(n.user)
    out: dict[str, str] = dict(n.delivered or {})
    if prefs.email_enabled and prefs.wants("email", n.kind) and "email" not in out:
        out["email"] = _send_email(n)
    if prefs.push_enabled and prefs.wants("push", n.kind) and "push" not in out:
        result = _send_push(n)
        if result:
            out["push"] = result
    if (prefs.telegram_enabled and prefs.telegram_chat_id and prefs.wants("telegram", n.kind)
            and "telegram" not in out):
        out["telegram"] = send_telegram(prefs.telegram_chat_id, f"*{_md(n.title)}*\n{_md(n.body)}")
    if out != (n.delivered or {}):
        n.delivered = out
        n.save(update_fields=["delivered"])
    return out


def _send_push(n: Notification) -> str | None:
    from notifications import push
    from notifications.models import PushDevice

    devices = list(PushDevice.objects.filter(user=n.user))
    if not devices:
        return None
    sent = 0
    for d in devices:
        r = push.send(d.token, n.title, n.body,
                      {"kind": n.kind, "notification_id": str(n.id), **(n.data or {})})
        if r == "sent":
            sent += 1
        elif r == "invalid":
            d.delete()
        elif r.startswith("skipped"):
            return r
    return f"sent to {sent}/{len(devices)}" if sent else "failed"


def _send_email(n: Notification) -> str:
    try:
        send_mail(
            subject=f"TRADΞOS: {n.title}",
            message=f"{n.body}\n\nManage alerts in the app under Settings → Alerts.",
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=[n.user.email],
            fail_silently=False,
        )
        return "sent"
    except Exception as exc:
        logger.warning("Email alert failed: %s", exc)
        return f"failed: {str(exc)[:80]}"


# ------------------------------------------------------------------ telegram
def _md(text: str) -> str:
    """Escape Telegram legacy Markdown control characters."""
    for ch in ("\\", "_", "*", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


def telegram_token() -> str:
    return getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""


def send_telegram(chat_id: str, text: str) -> str:
    token = telegram_token()
    if not token:
        return "skipped: no bot token"
    try:
        resp = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat_id, "text": text[:4000],
                                "parse_mode": "Markdown", "disable_web_page_preview": True},
                          timeout=10.0)
        return "sent" if resp.status_code == 200 else f"failed: HTTP {resp.status_code}"
    except Exception as exc:
        logger.warning("Telegram alert failed: %s", exc)
        return f"failed: {str(exc)[:80]}"


def start_telegram_link(user) -> dict[str, Any]:
    prefs = prefs_for(user)
    prefs.telegram_link_code = secrets.token_urlsafe(12)
    prefs.save(update_fields=["telegram_link_code", "updated_at"])
    username = getattr(settings, "TELEGRAM_BOT_USERNAME", "") or ""
    return {
        "code": prefs.telegram_link_code,
        "url": f"https://t.me/{username}?start={prefs.telegram_link_code}" if username else "",
        "configured": bool(telegram_token() and username),
    }


def handle_telegram_update(update: dict[str, Any]) -> bool:
    """`/start <code>` from the user's Telegram links their chat."""
    msg = (update or {}).get("message") or {}
    text = str(msg.get("text") or "").strip()
    chat_id = str((msg.get("chat") or {}).get("id") or "")
    if not text.startswith("/start ") or not chat_id:
        return False
    code = text.split(" ", 1)[1].strip()
    if not code:
        return False
    prefs = NotificationPreference.objects.filter(telegram_link_code=code).first()
    if prefs is None:
        send_telegram(chat_id, "That link has expired. Open TRADΞOS → Alerts and try again.")
        return False
    prefs.telegram_chat_id = chat_id
    prefs.telegram_enabled = True
    prefs.telegram_link_code = ""
    prefs.save(update_fields=["telegram_chat_id", "telegram_enabled", "telegram_link_code",
                              "updated_at"])
    send_telegram(chat_id, "Linked. TRADΞOS alerts will arrive here.")
    return True


__all__ = ["Kind", "notify", "prefs_for", "deliver_now", "start_telegram_link",
           "handle_telegram_update"]
