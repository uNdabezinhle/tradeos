"""Alert emission — logs + optional webhook/Sentry (E11)."""

from __future__ import annotations

import json
import logging
from typing import Any

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger("ops.alerts")


def emit_alert(
    name: str,
    *,
    severity: str = "sev3",
    message: str,
    detail: dict[str, Any] | None = None,
) -> None:
    payload = {
        "alert": name,
        "severity": severity,
        "message": message,
        "detail": detail or {},
    }
    log = logger.critical if severity == "sev1" else logger.error if severity == "sev2" else logger.warning
    log("ALERT %s", json.dumps(payload, default=str))

    # Dedup window
    key = f"alert:{name}:{severity}"
    if not cache.add(key, "1", timeout=300):
        return

    webhook = getattr(settings, "ALERT_WEBHOOK_URL", "") or ""
    if webhook:
        try:
            import httpx

            httpx.post(webhook, json=payload, timeout=5.0)
        except Exception:
            logger.exception("Alert webhook failed")

    sentry_dsn = getattr(settings, "SENTRY_DSN", "") or ""
    if sentry_dsn and severity in ("sev1", "sev2"):
        try:
            import sentry_sdk

            sentry_sdk.capture_message(f"[{severity}] {name}: {message}", level="error")
        except Exception:
            pass
