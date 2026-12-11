"""TradingView webhooks: alert → bot order.

Each bot gets a secret URL (/api/v1/hooks/tradingview/<token>/). Only the
token's SHA-256 is stored. Alert bodies may be JSON
({"action": "buy", "size_pct": 50, "comment": "...", "id": "..."}) or the bare
action word. Actions: buy/long, sell, short, cover, exit/close/flat.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.utils import timezone

from bots.models import Bot, WebhookEndpoint, WebhookSignal

ACTIONS = {"buy", "long", "sell", "short", "cover", "exit", "close", "flat"}
MAX_PER_HOUR = 60
# TradingView sends alerts from these addresses (their docs); enforced only when
# TRADINGVIEW_ENFORCE_IPS is on, because a proxy may hide the client address.
TRADINGVIEW_IPS = {"52.89.214.238", "34.212.75.30", "54.218.53.128", "52.32.178.7"}


class WebhookError(ValueError):
    def __init__(self, message: str, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(bot: Bot) -> tuple[WebhookEndpoint, str]:
    """Create or rotate the bot's URL. The plain token is returned once."""
    if bot.strategy_key != "tradingview":
        raise WebhookError("Webhooks are for bots using the 'TradingView alerts' strategy.",
                           "wrong_strategy")
    token = secrets.token_urlsafe(32)
    ep, _ = WebhookEndpoint.objects.update_or_create(
        bot=bot, defaults={"token_hash": _hash(token), "token_hint": token[-6:],
                           "enabled": True})
    return ep, token


def url_for(token: str) -> str:
    base = (getattr(settings, "PUBLIC_BASE_URL", "") or "").rstrip("/")
    return f"{base}/api/v1/hooks/tradingview/{token}/"


def message_template(allow_short: bool) -> str:
    return json.dumps({"action": "{{strategy.order.action}}",
                       "comment": "{{strategy.order.comment}}",
                       "id": "{{strategy.order.id}}-{{timenow}}"})


def parse(body: bytes, content_type: str) -> dict[str, Any]:
    text = body.decode("utf-8", errors="replace").strip()[:2000]
    data: dict[str, Any]
    try:
        loaded = json.loads(text) if text.startswith("{") else None
    except json.JSONDecodeError:
        loaded = None
    if isinstance(loaded, dict):
        data = loaded
    else:
        data = {"action": text.split()[0] if text else ""}
    action = str(data.get("action") or "").strip().lower()
    if action not in ACTIONS:
        raise WebhookError(f"Unknown action {action!r}. Use one of: {', '.join(sorted(ACTIONS))}.")
    data["action"] = action
    return data


def receive(token: str, body: bytes, content_type: str, client_ip: str = "") -> WebhookSignal:
    if getattr(settings, "TRADINGVIEW_ENFORCE_IPS", False) and client_ip not in TRADINGVIEW_IPS:
        raise WebhookError("Not found.", "not_found", 404)
    ep = WebhookEndpoint.objects.select_related("bot").filter(token_hash=_hash(token)).first()
    if ep is None or not ep.enabled:
        raise WebhookError("Not found.", "not_found", 404)
    bot = ep.bot
    recent = WebhookSignal.objects.filter(
        bot=bot, created_at__gte=timezone.now() - timedelta(hours=1)).count()
    if recent >= MAX_PER_HOUR:
        raise WebhookError(f"More than {MAX_PER_HOUR} alerts in the last hour.", "throttled", 429)
    data = parse(body, content_type)
    ext = str(data.get("id") or "")[:64]
    if ext and WebhookSignal.objects.filter(bot=bot, external_id=ext).exists():
        raise WebhookError("Duplicate alert id; ignored.", "duplicate", 409)
    ep.last_used_at = timezone.now()
    ep.save(update_fields=["last_used_at"])
    return WebhookSignal.objects.create(
        bot=bot, action=data["action"], external_id=ext,
        payload={k: data[k] for k in ("action", "size_pct", "comment", "ticker", "price", "id")
                 if k in data},
    )
