"""In-app inbox plus delivery preferences (email, Telegram)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class Kind(models.TextChoices):
    FILL = "fill", "Trade filled"
    RISK_EXIT = "risk_exit", "Stop-loss / take-profit / time exit"
    BOT_ERROR = "bot_error", "Bot stopped with an error"
    DEMOTION = "demotion", "Bot moved back to demo"
    RISK_GUARD = "risk_guard", "Account risk limit hit"
    PAYOUT = "payout", "Commission paid or owed"
    WALLET = "wallet", "Deposits and withdrawals"
    MARKET = "market", "Price-gap and market alerts"
    SYSTEM = "system", "System"


# Defaults per channel. Fills can be very frequent (scalpers), so email is off.
DEFAULT_EVENTS = {
    "email": {Kind.FILL: False, Kind.RISK_EXIT: True, Kind.BOT_ERROR: True,
              Kind.DEMOTION: True, Kind.RISK_GUARD: True, Kind.PAYOUT: True,
              Kind.WALLET: True, Kind.SYSTEM: True, Kind.MARKET: True},
    "push": {Kind.FILL: False, Kind.RISK_EXIT: True, Kind.BOT_ERROR: True,
             Kind.DEMOTION: True, Kind.RISK_GUARD: True, Kind.PAYOUT: True,
             Kind.WALLET: True, Kind.SYSTEM: True, Kind.MARKET: True},
    "telegram": {Kind.FILL: True, Kind.RISK_EXIT: True, Kind.BOT_ERROR: True,
                 Kind.DEMOTION: True, Kind.RISK_GUARD: True, Kind.PAYOUT: True,
                 Kind.WALLET: True, Kind.SYSTEM: True, Kind.MARKET: True},
}


class PushDevice(models.Model):
    """A phone / browser registered for Firebase Cloud Messaging."""

    class Platform(models.TextChoices):
        ANDROID = "android", "Android"
        IOS = "ios", "iOS"
        WEB = "web", "Web"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="push_devices")
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(max_length=8, choices=Platform.choices)
    label = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_seen_at"]


class NotificationPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="notification_prefs")
    email_enabled = models.BooleanField(default=False)
    telegram_enabled = models.BooleanField(default=False)
    push_enabled = models.BooleanField(default=True)  # only matters once a device is registered
    telegram_chat_id = models.CharField(max_length=32, blank=True, default="")
    telegram_link_code = models.CharField(max_length=32, blank=True, default="", db_index=True)
    # {"email": {"fill": false, ...}, "telegram": {...}} — missing keys use defaults.
    events = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def wants(self, channel: str, kind: str) -> bool:
        chosen = (self.events or {}).get(channel, {})
        if kind in chosen:
            return bool(chosen[kind])
        return bool(DEFAULT_EVENTS.get(channel, {}).get(kind, False))


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="notifications")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    title = models.CharField(max_length=140)
    body = models.TextField(max_length=1000, blank=True, default="")
    data = models.JSONField(default=dict, blank=True)
    # Same dedupe_key within a short window is dropped (e.g. repeated errors).
    dedupe_key = models.CharField(max_length=128, blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)
    delivered = models.JSONField(default=dict, blank=True)  # {"email": "sent", ...}
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"]),
                   models.Index(fields=["user", "read_at"])]
