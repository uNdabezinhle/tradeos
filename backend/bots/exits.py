"""Smarter exits: trailing stop, break-even stop, take-profit ladder.

Per-position state lives on Position (extreme_price, exit_state) so it
survives restarts; the rules themselves are in RiskManager.forced_exit.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

MAX_LADDER_STEPS = 5


def _s(q: Decimal) -> str:
    return format(abs(q).normalize(), "f")


def clean_ladder(raw: Any) -> list[dict[str, str]]:
    """Validate [{"at_pct": 3, "sell_pct": 33}, ...]; raise ValueError."""
    if raw in (None, "", []):
        return []
    if not isinstance(raw, list) or len(raw) > MAX_LADDER_STEPS:
        raise ValueError(f"Take-profit ladder: a list of up to {MAX_LADDER_STEPS} steps.")
    steps, total = [], Decimal("0")
    for item in raw:
        try:
            at, sell = Decimal(str(item["at_pct"])), Decimal(str(item["sell_pct"]))
        except (KeyError, TypeError, InvalidOperation) as exc:
            raise ValueError("Each step needs at_pct and sell_pct numbers.") from exc
        if not (Decimal("0.1") <= at <= Decimal("1000")) or not (Decimal("1") <= sell <= 100):
            raise ValueError("at_pct 0.1–1000 and sell_pct 1–100.")
        total += sell
        steps.append({"at_pct": str(at), "sell_pct": str(sell)})
    if total > 100:
        raise ValueError("The ladder sells more than 100% of the position.")
    steps.sort(key=lambda s: Decimal(s["at_pct"]))
    if len({s["at_pct"] for s in steps}) != len(steps):
        raise ValueError("Two steps at the same profit level.")
    return steps


def ladder_tuple(bot) -> tuple:
    return tuple((Decimal(s["at_pct"]), Decimal(s["sell_pct"]))
                 for s in (bot.take_profit_ladder or []))


def update_and_fields(bot, pos, mark: Decimal, *, save: bool = True) -> dict[str, Any]:
    """Advance the position's exit state with this price and return the
    RiskContext fields for it."""
    st = dict(pos.exit_state or {})
    changed = False
    if pos.quantity != 0 and pos.average_entry > 0:
        long = pos.quantity > 0
        ext = pos.extreme_price or pos.average_entry
        new = max(ext, mark) if long else min(ext, mark)
        if new != pos.extreme_price:
            pos.extreme_price = new
            changed = True
        if "initial" not in st:
            st["initial"] = _s(pos.quantity)
            changed = True
        if bot.breakeven_trigger_pct and not st.get("be"):
            move = (mark - pos.average_entry) / pos.average_entry * 100
            pnl = move if long else -move
            if pnl >= bot.breakeven_trigger_pct:
                st["be"] = True
                changed = True
    if changed:
        pos.exit_state = st
        if save:
            pos.save(update_fields=["extreme_price", "exit_state", "updated_at"])
    return {
        "trailing_stop_pct": bot.trailing_stop_pct,
        "extreme_price": pos.extreme_price if pos.quantity != 0 else None,
        "breakeven_armed": bool(st.get("be")),
        "tp_ladder": ladder_tuple(bot),
        "ladder_done": frozenset(st.get("ladder", [])),
        "initial_quantity": Decimal(st["initial"]) if st.get("initial") else None,
    }


def mark_ladder_step(pos, step: int | None) -> None:
    if step is None or pos.quantity == 0:
        return
    st = dict(pos.exit_state or {})
    st["ladder"] = sorted(set(st.get("ladder", [])) | {step})
    pos.exit_state = st
    pos.save(update_fields=["exit_state", "updated_at"])


def reset_on_open(pos, price: Decimal, quantity: Decimal) -> None:
    """Fresh exit state for a newly opened (or flipped) position."""
    pos.extreme_price = price
    pos.exit_state = {"initial": _s(quantity)}


def grow_on_add(pos, added: Decimal) -> None:
    st = dict(pos.exit_state or {})
    st["initial"] = _s(Decimal(st.get("initial", "0")) + abs(added))
    pos.exit_state = st
