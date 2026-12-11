"""Demo Luno ↔ Binance gap trading, on recorded premium samples.

A cycle buys on one exchange, waits ``transfer_minutes`` (prices move while
coins are in transit), then sells on the other at the first sample after
arrival. Costs: ``fee_pct`` on each of the three trades (the USDT/ZAR leg plus
two coin trades) and ``transfer_fee_zar`` twice (coins out, and moving the
proceeds back to where the next cycle starts). One cycle at a time.

Simulated only: no orders are placed anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")
H = Decimal("100")
Q = Decimal("0.0000000001")


@dataclass
class Params:
    direction: str = "both"
    trade_size_zar: Decimal = Decimal("50000")
    min_edge_pct: Decimal = Decimal("0.5")
    fee_pct: Decimal = Decimal("0.1")
    transfer_fee_zar: Decimal = Decimal("50")
    transfer_minutes: int = 30

    def cost_pct(self, size: Decimal) -> Decimal:
        return self.fee_pct * 3 + (self.transfer_fee_zar * 2 / size * H if size else ZERO)


@dataclass
class Cycle:
    direction: str
    size_zar: Decimal
    quantity: Decimal
    expected_edge_pct: Decimal
    opened_at: Any
    arrives_at: Any
    closed_at: Any = None
    proceeds_zar: Decimal | None = None
    pnl_zar: Decimal | None = None


def _f(p: Params) -> Decimal:
    return 1 - p.fee_pct / H


def maybe_open(s, p: Params, balance: Decimal) -> Cycle | None:
    """Open a cycle on sample ``s`` if the expected net edge clears the bar."""
    size = min(p.trade_size_zar, balance)
    if size <= p.transfer_fee_zar * 4:
        return None
    cost = p.cost_pct(size)
    options = []
    if p.direction in ("both", "sell_luno"):
        options.append(("sell_luno", Decimal(s.edge_sell_luno_pct) - cost))
    if p.direction in ("both", "sell_binance"):
        options.append(("sell_binance", Decimal(s.edge_sell_binance_pct) - cost))
    if not options:
        return None
    direction, net = max(options, key=lambda o: o[1])
    if net < p.min_edge_pct:
        return None
    f = _f(p)
    if direction == "sell_luno":  # rand → USDT (Luno) → coin (Binance)
        usdt = size / Decimal(s.usdtzar_ask) * f
        qty = usdt / Decimal(s.binance_ask) * f
    else:  # rand → coin (Luno)
        qty = size / Decimal(s.luno_ask) * f
    return Cycle(direction, size, qty.quantize(Q), net.quantize(Decimal("0.0001")),
                 s.taken_at, s.taken_at + timedelta(minutes=p.transfer_minutes))


def close(c: Cycle, s, p: Params) -> Cycle:
    f = _f(p)
    if c.direction == "sell_luno":  # coin → rand on Luno
        zar = c.quantity * Decimal(s.luno_bid) * f
    else:  # coin → USDT on Binance → rand on Luno
        zar = c.quantity * Decimal(s.binance_bid) * f * Decimal(s.usdtzar_bid) * f
    zar -= p.transfer_fee_zar * 2
    c.closed_at = s.taken_at
    c.proceeds_zar = zar.quantize(Decimal("0.01"))
    c.pnl_zar = (c.proceeds_zar - c.size_zar).quantize(Decimal("0.01"))
    return c


def simulate(samples, p: Params, starting_balance: Decimal) -> dict[str, Any]:
    """Replay samples (oldest first) and report what the bot would have done."""
    balance = starting_balance
    open_cycle: Cycle | None = None
    cycles: list[Cycle] = []
    for s in samples:
        if open_cycle and s.taken_at >= open_cycle.arrives_at:
            close(open_cycle, s, p)
            balance += open_cycle.proceeds_zar
            cycles.append(open_cycle)
            open_cycle = None
        if open_cycle is None:
            c = maybe_open(s, p, balance)
            if c:
                balance -= c.size_zar
                open_cycle = c
    return report(cycles, starting_balance, balance, open_cycle)


def report(cycles: list, start: Decimal, balance: Decimal, open_cycle=None) -> dict[str, Any]:
    pnl = sum((c.pnl_zar for c in cycles), ZERO)
    wins = sum(1 for c in cycles if c.pnl_zar > 0)
    in_transit = open_cycle.size_zar if open_cycle else ZERO
    return {
        "cycles": len(cycles),
        "wins": wins,
        "win_rate_pct": str((Decimal(wins) / len(cycles) * H).quantize(Decimal("0.1")))
        if cycles else None,
        "pnl_zar": str(pnl.quantize(Decimal("0.01"))),
        "return_pct": str((pnl / start * H).quantize(Decimal("0.01"))) if start else "0",
        "balance_zar": str(balance.quantize(Decimal("0.01"))),
        "in_transit_zar": str(in_transit),
        "avg_expected_edge_pct": str((sum((c.expected_edge_pct for c in cycles), ZERO)
                                      / len(cycles)).quantize(Decimal("0.01")))
        if cycles else None,
        "recent": [{"direction": c.direction, "size_zar": str(c.size_zar),
                    "expected_edge_pct": str(c.expected_edge_pct),
                    "opened_at": c.opened_at, "closed_at": c.closed_at,
                    "pnl_zar": str(c.pnl_zar)} for c in cycles[-20:][::-1]],
    }


def params_of(bot) -> Params:
    return Params(direction=bot.direction, trade_size_zar=bot.trade_size_zar,
                  min_edge_pct=bot.min_edge_pct, fee_pct=bot.fee_pct,
                  transfer_fee_zar=bot.transfer_fee_zar,
                  transfer_minutes=bot.transfer_minutes)


def step_bots(sample) -> int:
    """Run every active demo gap bot for this asset on a fresh sample."""
    from django.db import transaction

    from markets.models import GapBot, GapCycle

    acted = 0
    for bot in GapBot.objects.filter(active=True, asset=sample.asset):
        p = params_of(bot)
        with transaction.atomic():
            bot = GapBot.objects.select_for_update().get(pk=bot.pk)
            open_c = bot.cycles.filter(status=GapCycle.Status.IN_TRANSIT).first()
            if open_c and sample.taken_at >= open_c.arrives_at:
                c = close(Cycle(open_c.direction, open_c.size_zar, open_c.quantity,
                                open_c.expected_edge_pct, open_c.opened_at,
                                open_c.arrives_at), sample, p)
                open_c.status = GapCycle.Status.CLOSED
                open_c.closed_at, open_c.proceeds_zar, open_c.pnl_zar = (
                    c.closed_at, c.proceeds_zar, c.pnl_zar)
                open_c.save()
                bot.balance_zar += c.proceeds_zar
                bot.save(update_fields=["balance_zar"])
                open_c, acted = None, acted + 1
            if open_c is None:
                c = maybe_open(sample, p, bot.balance_zar)
                if c:
                    GapCycle.objects.create(
                        bot=bot, direction=c.direction, size_zar=c.size_zar,
                        quantity=c.quantity, expected_edge_pct=c.expected_edge_pct,
                        opened_at=c.opened_at, arrives_at=c.arrives_at)
                    bot.balance_zar -= c.size_zar
                    bot.save(update_fields=["balance_zar"])
                    acted += 1
    return acted
