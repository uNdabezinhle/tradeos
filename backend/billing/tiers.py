"""
Subscription tiers — SA-first ZAR pricing (DOCUMENT.md §5.2).

No performance fees. Limits enforced server-side (FR-080/082).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Tier:
    key: str
    display_name: str
    price_zar_monthly: int  # 0 = free
    price_usd_monthly: int  # indicative
    shadow_bots: int | None  # None = unlimited
    live_bots: int | None
    venues: list[str] | None  # None = all; empty = paper only
    backtest_days: int | None  # None = full history
    strategies: str  # "one" | "all"
    export_csv: bool
    api_access: bool
    seats_included: int  # 1 for solo tiers; Desk includes 5


TIERS: dict[str, Tier] = {
    "shadow": Tier(
        key="shadow",
        display_name="Shadow",
        price_zar_monthly=0,
        price_usd_monthly=0,
        shadow_bots=2,
        live_bots=0,
        venues=["paper"],
        backtest_days=30,
        strategies="one",
        export_csv=False,
        api_access=False,
        seats_included=1,
    ),
    "trader": Tier(
        key="trader",
        display_name="Trader",
        price_zar_monthly=299,
        price_usd_monthly=16,
        shadow_bots=10,
        live_bots=3,
        venues=["paper", "binance", "binance_futures", "alpaca", "luno", "metatrader"],
        backtest_days=730,
        strategies="all",
        export_csv=True,
        api_access=False,
        seats_included=1,
    ),
    "pro": Tier(
        key="pro",
        display_name="Pro",
        price_zar_monthly=899,
        price_usd_monthly=48,
        shadow_bots=None,
        live_bots=15,
        venues=None,
        backtest_days=None,
        strategies="all",
        export_csv=True,
        api_access=True,
        seats_included=1,
    ),
    "desk": Tier(
        key="desk",
        display_name="Desk",
        price_zar_monthly=3500,
        price_usd_monthly=185,
        shadow_bots=None,
        live_bots=None,
        venues=None,
        backtest_days=None,
        strategies="all",
        export_csv=True,
        api_access=True,
        seats_included=5,
    ),
}


def get_tier(key: str) -> Tier:
    return TIERS.get(key, TIERS["shadow"])


def tier_to_dict(t: Tier) -> dict[str, Any]:
    return {
        "key": t.key,
        "display_name": t.display_name,
        "price_zar_monthly": t.price_zar_monthly,
        "price_usd_monthly": t.price_usd_monthly,
        "shadow_bots": t.shadow_bots,
        "live_bots": t.live_bots,
        "venues": t.venues,
        "backtest_days": t.backtest_days,
        "strategies": t.strategies,
        "export_csv": t.export_csv,
        "api_access": t.api_access,
        "seats_included": t.seats_included,
        "performance_fees": False,  # hard line FR-082
    }
