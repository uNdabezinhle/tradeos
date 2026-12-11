"""Watchlist alerts: evaluate price / indicator conditions on closed candles."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from typing import Any

from django.utils import timezone

from markets.models import WatchAlert

logger = logging.getLogger("markets")
MAX_PER_USER = 25


def fetch_candles(venue: str, symbol: str, interval: str, limit: int = 220):
    from bots.engine import _await, closed_candles
    from bots.venues import data_adapter

    adapter = data_adapter(venue)
    candles = _await(adapter, adapter.get_candles(symbol, interval, limit=limit))
    return closed_candles(candles, interval, int(time.time()))


def describe(alert: WatchAlert) -> str:
    from bots.rules import describe as rule_describe

    try:
        return rule_describe(alert.condition)
    except Exception:
        return "condition"


def check_now(venue: str, symbol: str, interval: str, condition: dict) -> dict[str, Any]:
    from bots.rules import evaluate_condition, lookback

    need = min(220, lookback({"long_entry": condition}) + 5)
    candles = fetch_candles(venue, symbol, interval, limit=max(need, 30))
    result, values = evaluate_condition(condition, candles)
    return {"met": result, "values": values,
            "last_close": str(candles[-1].close) if candles else None,
            "candle_ts": candles[-1].ts if candles else None}


def run_checks() -> dict[str, int]:
    """Called every minute. Each (venue, pair, interval) is fetched once; each
    alert is evaluated once per newly closed candle."""
    from bots.rules import evaluate_condition
    from notifications.models import Kind
    from notifications.services import notify

    groups: dict[tuple, list[WatchAlert]] = defaultdict(list)
    for a in WatchAlert.objects.filter(active=True).select_related("user"):
        groups[(a.venue, a.symbol, a.interval)].append(a)
    fired = checked = errors = 0
    for (venue, symbol, interval), alerts in groups.items():
        try:
            candles = fetch_candles(venue, symbol, interval)
        except Exception as exc:
            errors += 1
            msg = f"Couldn't load {symbol} on {venue}: {exc}"[:255]
            WatchAlert.objects.filter(id__in=[a.id for a in alerts]).update(last_error=msg)
            continue
        if not candles:
            continue
        last_ts = candles[-1].ts
        for a in alerts:
            if a.last_candle_ts == last_ts:
                continue
            checked += 1
            try:
                met, values = evaluate_condition(a.condition, candles)
            except Exception as exc:
                a.last_error = str(exc)[:255]
                a.save(update_fields=["last_error"])
                continue
            update = {"last_candle_ts": last_ts, "last_error": ""}
            if met is True and a.armed:
                shown = ", ".join(f"{k} {v:g}" for k, v in values.items() if v is not None)
                notify(a.user, Kind.MARKET, f"{symbol}: {describe(a)}",
                       (f"{a.note}. " if a.note else "") + f"{interval} close "
                       f"{candles[-1].close}" + (f" ({shown})" if shown else "") + f" on {venue}.",
                       data={"watch_alert_id": a.id, "symbol": symbol})
                fired += 1
                update.update({"armed": False, "last_fired_at": timezone.now()})
                if not a.repeat:
                    update["active"] = False
            elif met is False and not a.armed:
                update["armed"] = True
            WatchAlert.objects.filter(pk=a.pk).update(**update)
    return {"groups": len(groups), "checked": checked, "fired": fired, "errors": errors}
