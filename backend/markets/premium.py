"""Sample the Luno vs Binance gap and fire alerts.

premium = Luno ZAR mid ÷ (Binance USDT mid × Luno USDT/ZAR mid) − 1

The conversion uses Luno's own USDT/ZAR market, the rate a South African
trader can actually use. Gross edges use the prices you'd really hit (bid when
selling, ask when buying) but leave out trading fees, withdrawal fees,
transfer time and exchange-control limits.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
from django.conf import settings
from django.db.models import Avg, Max, Min
from django.utils import timezone

from markets.models import PremiumAlert, PremiumSample

logger = logging.getLogger("markets")
LUNO = {"BTC": "XBTZAR", "ETH": "ETHZAR"}
BINANCE = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
H = Decimal("100")


def _luno(pair: str) -> tuple[Decimal, Decimal]:
    data = httpx.get("https://api.luno.com/api/1/ticker", params={"pair": pair},
                     timeout=8.0).json()
    return Decimal(data["bid"]), Decimal(data["ask"])


def _binance(symbol: str) -> tuple[Decimal, Decimal]:
    data = httpx.get("https://api.binance.com/api/v3/ticker/bookTicker",
                     params={"symbol": symbol}, timeout=8.0).json()
    return Decimal(data["bidPrice"]), Decimal(data["askPrice"])


def compute(asset: str, luno: tuple, binance: tuple, fx: tuple) -> dict[str, Decimal]:
    lb, la = luno
    bb, ba = binance
    fb, fa = fx
    if min(lb, la, bb, ba, fb, fa) <= 0:
        raise ValueError("empty order book")
    luno_mid, bin_mid, fx_mid = (lb + la) / 2, (bb + ba) / 2, (fb + fa) / 2
    q = Decimal("0.0001")
    return {
        "premium_pct": ((luno_mid / (bin_mid * fx_mid) - 1) * H).quantize(q),
        # buy BTC on Binance with USDT bought for rand, sell BTC on Luno for rand
        "edge_sell_luno_pct": ((lb / (ba * fa) - 1) * H).quantize(q),
        # buy BTC on Luno for rand, sell on Binance for USDT, sell USDT for rand
        "edge_sell_binance_pct": ((bb * fb / la - 1) * H).quantize(q),
    }


def sample(assets=("BTC", "ETH")) -> list[PremiumSample]:
    try:
        fx = _luno("USDTZAR")
    except Exception as exc:
        logger.warning("USDTZAR unavailable: %s", exc)
        return []
    out = []
    now = timezone.now()
    for asset in assets:
        try:
            lp, bp = _luno(LUNO[asset]), _binance(BINANCE[asset])
            vals = compute(asset, lp, bp, fx)
        except Exception as exc:
            logger.warning("Premium sample failed for %s: %s", asset, exc)
            continue
        out.append(PremiumSample.objects.create(
            asset=asset, luno_bid=lp[0], luno_ask=lp[1], binance_bid=bp[0], binance_ask=bp[1],
            usdtzar_bid=fx[0], usdtzar_ask=fx[1], taken_at=now, **vals))
    for s in out:
        check_alerts(s)
        try:
            from markets.gap import step_bots

            step_bots(s)
        except Exception:
            logger.exception("Demo gap bots failed on %s", s.asset)
    return out


def check_alerts(s: PremiumSample) -> int:
    from notifications.models import Kind
    from notifications.services import notify

    fired = 0
    for alert in PremiumAlert.objects.filter(asset=s.asset, active=True).select_related("user"):
        hit = alert.hit(s.premium_pct)
        if hit and alert.armed:
            word = "above" if alert.direction == PremiumAlert.Direction.ABOVE else "below"
            notify(alert.user, Kind.MARKET,
                   f"{s.asset} Luno premium {s.premium_pct:+.2f}%",
                   f"Now {word} your {alert.threshold_pct}% alert. Luno R{s.luno_bid:,.0f} bid "
                   f"vs Binance {s.binance_ask:,.2f} USDT at R{s.usdtzar_ask:.2f}/USDT. "
                   f"Gross edge selling on Luno {s.edge_sell_luno_pct:+.2f}%, before fees "
                   "and transfer costs.",
                   data={"asset": s.asset, "premium_pct": str(s.premium_pct)})
            alert.armed = False
            alert.last_fired_at = timezone.now()
            alert.save(update_fields=["armed", "last_fired_at"])
            fired += 1
        elif not hit and not alert.armed:
            alert.armed = True
            alert.save(update_fields=["armed"])
    return fired


def round_trip_cost_pct() -> Decimal:
    return Decimal(str(getattr(settings, "PREMIUM_ROUND_TRIP_COST_PCT", "1.0")))


def summary(asset: str, hours: int = 168) -> dict[str, Any]:
    since = timezone.now() - timedelta(hours=hours)
    qs = PremiumSample.objects.filter(asset=asset, taken_at__gte=since)
    latest = PremiumSample.objects.filter(asset=asset).first()
    stats = qs.aggregate(avg=Avg("premium_pct"), lo=Min("premium_pct"), hi=Max("premium_pct"))
    points = list(qs.order_by("taken_at").values_list("taken_at", "premium_pct"))
    step = max(1, len(points) // 300)  # at most ~300 points for the chart
    history = [{"t": t.isoformat(), "p": str(p)} for t, p in points[::step]]
    pct_rank = None
    if latest and points:
        below = sum(1 for _, p in points if p < latest.premium_pct)
        pct_rank = round(below / len(points) * 100)
    cost = round_trip_cost_pct()
    current = None
    if latest:
        best = max(latest.edge_sell_luno_pct, latest.edge_sell_binance_pct)
        current = {
            "taken_at": latest.taken_at, "premium_pct": str(latest.premium_pct),
            "luno_bid": str(latest.luno_bid), "luno_ask": str(latest.luno_ask),
            "binance_bid": str(latest.binance_bid), "binance_ask": str(latest.binance_ask),
            "usdtzar": str(((latest.usdtzar_bid + latest.usdtzar_ask) / 2).quantize(
                Decimal("0.0001"))),
            "edge_sell_luno_pct": str(latest.edge_sell_luno_pct),
            "edge_sell_binance_pct": str(latest.edge_sell_binance_pct),
            "net_edge_estimate_pct": str((best - cost).quantize(Decimal("0.01"))),
            "stale": latest.taken_at < timezone.now() - timedelta(minutes=20),
        }
    def s(v):
        return str(Decimal(v).quantize(Decimal("0.01"))) if v is not None else None

    return {
        "asset": asset, "hours": hours, "current": current,
        "stats": {"avg_pct": s(stats["avg"]), "min_pct": s(stats["lo"]),
                  "max_pct": s(stats["hi"]), "current_percentile": pct_rank,
                  "samples": len(points)},
        "assumed_round_trip_cost_pct": str(cost),
        "history": history,
        "note": ("Gross edges exclude trading and withdrawal fees, transfer time and price "
                 "moves while funds move. Moving rand offshore and back is subject to SARB "
                 "exchange-control allowances (e.g. the single discretionary allowance); this "
                 "is information, not advice."),
    }


def prune(days: int = 90) -> int:
    cutoff = timezone.now() - timedelta(days=days)
    return PremiumSample.objects.filter(taken_at__lt=cutoff).delete()[0]
