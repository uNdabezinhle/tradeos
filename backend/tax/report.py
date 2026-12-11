"""SARS tax-year report of a user's trading (South Africa).

Not tax advice. It organises the numbers a taxpayer (or their tax practitioner)
needs; whether gains are capital or revenue depends on intention and facts, so
both views are shown.

* Tax year "2027" runs 1 March 2026 – 28 February 2027 (SAST).
* Spot crypto: disposals matched first-in-first-out per asset across all the
  user's bots (SARS allows specific identification or FIFO for crypto, not
  weighted average). Fees are added to base cost and taken off proceeds.
* Futures / CFDs (binance_futures, metatrader): realised profit and loss per
  closing trade, funding and fees included, listed separately as derivative
  results.
* Rand amounts use the rate stored on each live fill; where it's missing
  today's rate is used and the line is flagged ``estimated``.
* Marketplace commission earned / paid (settled) is listed as other income /
  expenses.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict, deque
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.utils import timezone

from tax.fx import base_of, quote_of, zar_per_quote

ZERO = Decimal("0")
CENT = Decimal("0.01")
DERIVATIVE_VENUES = {"binance_futures", "metatrader"}
# Individuals' annual capital-gain exclusion by tax year (SARS). Later years use
# the last known figure and are flagged.
ANNUAL_EXCLUSION = {2025: Decimal("40000"), 2026: Decimal("40000"), 2027: Decimal("50000")}
INCLUSION_RATE_INDIVIDUAL = Decimal("0.40")


def tax_year_bounds(year: int) -> tuple[datetime, datetime]:
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime(year - 1, 3, 1), tz),
            timezone.make_aware(datetime(year, 3, 1), tz))


def tax_year_of(dt: datetime) -> int:
    local = timezone.localtime(dt)
    return local.year + 1 if local.month >= 3 else local.year


def current_tax_year() -> int:
    return tax_year_of(timezone.now())


class _Rates:
    def __init__(self):
        self._now: dict[str, Decimal | None] = {}

    def for_trade(self, t) -> tuple[Decimal | None, bool]:
        if t.fx_zar:
            return t.fx_zar, False
        q = quote_of(t.symbol)
        if q == "ZAR":
            return Decimal("1"), False
        if q not in self._now:
            try:
                self._now[q] = zar_per_quote(t.symbol)
            except Exception:
                self._now[q] = None
        return self._now[q], True


def _fee_in_quote(t) -> Decimal:
    fee = t.fee or ZERO
    if t.fee_asset and t.fee_asset.upper() == base_of(t.symbol):
        return fee * t.price
    return fee


def build(user, year: int, *, mode: str = "live") -> dict[str, Any]:
    from bots.models import Trade
    from marketplace.models import CommissionCharge

    start, end = tax_year_bounds(year)
    trades = (Trade.objects.filter(bot__owner=user, execution_mode=mode, executed_at__lt=end)
              .select_related("bot").order_by("executed_at", "created_at"))
    rates = _Rates()
    lots: dict[str, deque] = defaultdict(deque)
    disposals: list[dict[str, Any]] = []
    derivatives: list[dict[str, Any]] = []
    deriv_pos: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"qty": ZERO, "avg": ZERO})
    warnings: set[str] = set()

    for t in trades:
        rate, estimated = rates.for_trade(t)
        in_year = start <= t.executed_at < end
        if rate is None:
            if in_year:
                warnings.add(f"No rand rate for {quote_of(t.symbol)}-quoted trades; "
                             "they're left out. Convert them yourself.")
            continue
        fee_q = _fee_in_quote(t)
        if t.bot.venue in DERIVATIVE_VENUES:
            key = f"{t.bot_id}:{t.symbol}"
            p = deriv_pos[key]
            signed = t.quantity if t.side == "buy" else -t.quantity
            realised = -fee_q
            if p["qty"] == 0 or (p["qty"] > 0) == (signed > 0):
                new = p["qty"] + signed
                p["avg"] = (p["avg"] * abs(p["qty"]) + t.price * t.quantity) / abs(new)
                p["qty"] = new
            else:
                closed = min(abs(p["qty"]), t.quantity)
                direction = Decimal("1") if p["qty"] > 0 else Decimal("-1")
                realised += (t.price - p["avg"]) * closed * direction
                rest = t.quantity - closed
                p["qty"] += closed if p["qty"] < 0 else -closed
                if rest > 0:
                    p["qty"] = rest if signed > 0 else -rest
                    p["avg"] = t.price
                elif p["qty"] == 0:
                    p["avg"] = ZERO
            if in_year:
                derivatives.append({
                    "date": timezone.localtime(t.executed_at).date().isoformat(),
                    "bot": t.bot.name, "venue": t.bot.venue, "symbol": t.symbol,
                    "side": t.side, "quantity": t.quantity,
                    "realised_quote": realised, "realised_zar": realised * rate,
                    "rate": rate, "estimated": estimated,
                })
            continue

        asset = base_of(t.symbol)
        if t.side == "buy":
            cost_zar = (t.quantity * t.price + fee_q) * rate
            lots[asset].append({"qty": t.quantity, "unit_cost_zar": cost_zar / t.quantity,
                                "date": t.executed_at, "estimated": estimated})
            continue
        # Sell: match against the oldest lots.
        remaining = t.quantity
        proceeds_zar = (t.quantity * t.price - fee_q) * rate
        base_cost = ZERO
        acquired: list[str] = []
        est = estimated
        while remaining > 0 and lots[asset]:
            lot = lots[asset][0]
            take = min(lot["qty"], remaining)
            base_cost += take * lot["unit_cost_zar"]
            acquired.append(timezone.localtime(lot["date"]).date().isoformat())
            est = est or lot["estimated"]
            lot["qty"] -= take
            remaining -= take
            if lot["qty"] <= 0:
                lots[asset].popleft()
        if in_year:
            if remaining > 0:
                warnings.add(f"Some {asset} sold has no recorded purchase (bought outside "
                             "TRADΞOS?). Its base cost is shown as 0: add the real cost.")
            disposals.append({
                "date": timezone.localtime(t.executed_at).date().isoformat(),
                "bot": t.bot.name, "venue": t.bot.venue, "asset": asset, "symbol": t.symbol,
                "quantity": t.quantity, "proceeds_zar": proceeds_zar, "base_cost_zar": base_cost,
                "gain_zar": proceeds_zar - base_cost,
                "acquired": f"{min(acquired)}…{max(acquired)}" if acquired else "unknown",
                "unmatched_quantity": remaining, "rate": rate, "estimated": est,
            })

    # Marketplace commission (settled during the year), converted at today's rate.
    usd_rate = None
    try:
        usd_rate = zar_per_quote("X/USDT")
    except Exception:
        usd_rate = None
    earned = CommissionCharge.objects.filter(creator=user, status="settled",
                                             settled_at__gte=start, settled_at__lt=end)
    paid = CommissionCharge.objects.filter(subscriber=user, status="settled",
                                           settled_at__gte=start, settled_at__lt=end)
    earned_usdt = sum((c.creator_amount for c in earned), ZERO)
    paid_usdt = sum((c.commission for c in paid), ZERO)
    if (earned_usdt or paid_usdt) and usd_rate is None:
        warnings.add("Commission amounts couldn't be converted to rand; shown in USDT.")

    spot_gain = sum((d["gain_zar"] for d in disposals), ZERO)
    deriv_gain = sum((d["realised_zar"] for d in derivatives), ZERO)
    exclusion = ANNUAL_EXCLUSION.get(year, ANNUAL_EXCLUSION[max(ANNUAL_EXCLUSION)])
    if year not in ANNUAL_EXCLUSION:
        warnings.add(f"Annual exclusion for {year} assumed R{exclusion:,.0f}; check SARS.")
    after_excl = spot_gain - exclusion if spot_gain > exclusion else (
        spot_gain + exclusion if spot_gain < -exclusion else ZERO)
    taxable_capital = after_excl * INCLUSION_RATE_INDIVIDUAL if after_excl > 0 else ZERO
    if any(d["estimated"] for d in disposals + derivatives):
        warnings.add("Some rand amounts use today's exchange rate because the fill rate "
                     "wasn't recorded; they're marked estimated.")

    def q(x: Decimal) -> str:
        return str(x.quantize(CENT))

    return {
        "tax_year": year,
        "period": {"from": start.date().isoformat(), "to": (end.date()).isoformat()},
        "mode": mode,
        "currency": "ZAR",
        "spot": {
            "disposals": len(disposals),
            "proceeds": q(sum((d["proceeds_zar"] for d in disposals), ZERO)),
            "base_cost": q(sum((d["base_cost_zar"] for d in disposals), ZERO)),
            "net_gain": q(spot_gain),
            "method": "FIFO",
        },
        "derivatives": {"closing_trades": sum(1 for d in derivatives if d["realised_quote"] != 0),
                        "net_result": q(deriv_gain)},
        "commission": {
            "earned_usdt": q(earned_usdt), "paid_usdt": q(paid_usdt),
            "earned_zar": q(earned_usdt * usd_rate) if usd_rate else None,
            "paid_zar": q(paid_usdt * usd_rate) if usd_rate else None,
        },
        "views": {
            "capital": {
                "label": "If held as investments (capital gains, individual)",
                "net_capital_gain": q(spot_gain),
                "annual_exclusion": q(exclusion),
                "after_exclusion": q(after_excl),
                "inclusion_rate": "40%",
                "taxable_amount": q(taxable_capital),
                "note": "Derivative results and commission are normally revenue even here.",
            },
            "revenue": {
                "label": "If trading as a business (revenue, income tax)",
                "taxable_amount": q(spot_gain + deriv_gain + (earned_usdt - paid_usdt)
                                    * (usd_rate or ZERO)),
                "note": "No annual exclusion or inclusion rate; losses offset other income.",
            },
        },
        "warnings": sorted(warnings),
        "disclaimer": ("Not tax advice. Frequent, automated trading is often treated as "
                       "revenue by SARS, but it depends on your intention and facts. Check "
                       "with a registered tax practitioner before filing."),
        "lines": {"disposals": disposals, "derivatives": derivatives},
    }


def to_csv(report: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f"TRADΞOS tax report, tax year {report['tax_year']} "
                f"({report['period']['from']} to {report['period']['to']}), {report['mode']}"])
    w.writerow([report["disclaimer"]])
    w.writerow([])
    w.writerow(["SPOT DISPOSALS (FIFO)"])
    w.writerow(["date", "asset", "pair", "venue", "bot", "quantity", "proceeds_zar",
                "base_cost_zar", "gain_zar", "acquired", "unmatched_qty", "zar_rate",
                "estimated"])
    for d in report["lines"]["disposals"]:
        w.writerow([d["date"], d["asset"], d["symbol"], d["venue"], d["bot"], d["quantity"],
                    d["proceeds_zar"].quantize(CENT), d["base_cost_zar"].quantize(CENT),
                    d["gain_zar"].quantize(CENT), d["acquired"], d["unmatched_quantity"],
                    d["rate"], "yes" if d["estimated"] else "no"])
    w.writerow([])
    w.writerow(["DERIVATIVES (futures / CFDs)"])
    w.writerow(["date", "pair", "venue", "bot", "side", "quantity", "realised_quote",
                "realised_zar", "zar_rate", "estimated"])
    for d in report["lines"]["derivatives"]:
        w.writerow([d["date"], d["symbol"], d["venue"], d["bot"], d["side"], d["quantity"],
                    d["realised_quote"].quantize(CENT), d["realised_zar"].quantize(CENT),
                    d["rate"], "yes" if d["estimated"] else "no"])
    w.writerow([])
    w.writerow(["SUMMARY (ZAR)"])
    s, v = report["spot"], report["views"]
    for label, val in [("Spot proceeds", s["proceeds"]), ("Spot base cost", s["base_cost"]),
                       ("Spot net gain", s["net_gain"]),
                       ("Derivatives net result", report["derivatives"]["net_result"]),
                       ("Commission earned (USDT)", report["commission"]["earned_usdt"]),
                       ("Commission paid (USDT)", report["commission"]["paid_usdt"]),
                       ("Capital view: annual exclusion", v["capital"]["annual_exclusion"]),
                       ("Capital view: taxable amount (40%)", v["capital"]["taxable_amount"]),
                       ("Revenue view: taxable amount", v["revenue"]["taxable_amount"])]:
        w.writerow([label, val])
    for warning in report["warnings"]:
        w.writerow(["Note", warning])
    return out.getvalue()
