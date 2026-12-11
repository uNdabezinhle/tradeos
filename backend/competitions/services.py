"""Joining, lifecycle (start / finish) and standings."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from bots.models import Bot, EquitySnapshot, Trade
from competitions.models import Competition, Entry

ZERO = Decimal("0")


class CompetitionError(ValueError):
    def __init__(self, message: str, code: str = "competition_error"):
        super().__init__(message)
        self.code = code


def phase_now(c: Competition) -> str:
    now = timezone.now()
    if now < c.starts_at:
        return Competition.Phase.UPCOMING
    if now < c.ends_at:
        return Competition.Phase.ACTIVE
    return Competition.Phase.FINISHED


def join(c: Competition, user, data: dict[str, Any]) -> Entry:
    """Create the entrant's dedicated contest bot. Every entrant gets the same
    starting balance (a contest figure, not wallet money) on the same venue."""
    from bots.presets import PRESETS_BY_KEY, bot_fields
    from bots.strategies import get_strategy

    if phase_now(c) == Competition.Phase.FINISHED:
        raise CompetitionError("This competition has ended.", "finished")
    if c.entries.count() >= c.max_entries:
        raise CompetitionError("This competition is full.", "full")
    nickname = str(data.get("nickname") or "").strip()[:32]
    if len(nickname) < 3:
        raise CompetitionError("Pick a nickname of at least 3 characters.", "nickname")
    symbol = str(data.get("symbol") or (c.symbols[0] if c.symbols else "BTC/USDT"))
    if c.symbols and symbol not in c.symbols:
        raise CompetitionError(f"Choose one of: {', '.join(c.symbols)}.", "symbol")

    fields: dict[str, Any]
    if data.get("preset"):
        if data["preset"] not in PRESETS_BY_KEY:
            raise CompetitionError("Unknown preset.", "strategy")
        fields = bot_fields(data["preset"])
    elif data.get("custom_strategy_id"):
        from bots.models import CustomStrategy

        saved = CustomStrategy.objects.filter(pk=data["custom_strategy_id"], owner=user).first()
        if saved is None:
            raise CompetitionError("Saved strategy not found.", "strategy")
        fields = {"strategy_key": "custom_rules", "strategy_params": {"rules": saved.rules},
                  "interval": data.get("interval") or "1h"}
    else:
        fields = {"strategy_key": str(data.get("strategy_key") or ""),
                  "strategy_params": data.get("strategy_params") or {},
                  "interval": data.get("interval") or "1h"}
    if data.get("interval"):
        fields["interval"] = data["interval"]
    if c.intervals and fields["interval"] not in c.intervals:
        raise CompetitionError(f"Use one of these intervals: {', '.join(c.intervals)}.",
                               "interval")
    try:
        strategy = get_strategy(fields["strategy_key"])
        if strategy.key == "tradingview":
            raise ValueError("TradingView-driven bots can't enter contests.")
        fields["strategy_params"] = strategy.validate_params(fields["strategy_params"])
    except ValueError as exc:
        raise CompetitionError(str(exc), "strategy") from exc

    if Entry.objects.filter(competition=c, user=user).exists():
        raise CompetitionError("You've already entered.", "duplicate")
    if Entry.objects.filter(competition=c, nickname__iexact=nickname).exists():
        raise CompetitionError("That nickname is taken.", "duplicate")
    risk = {k: fields.get(k) for k in ("max_position_pct", "stop_loss_pct", "take_profit_pct",
                                         "max_drawdown_pct", "max_hold_minutes")}
    with transaction.atomic():
        bot = Bot.objects.create(
            owner=user, name=f"{c.name[:60]} · {nickname}"[:128], venue=c.venue,
            symbol=symbol, interval=fields["interval"], strategy_key=fields["strategy_key"],
            strategy_params=fields["strategy_params"], allocation=c.starting_balance,
            execution_mode=Bot.ExecutionMode.SHADOW,
            status=(Bot.Status.RUNNING if phase_now(c) == Competition.Phase.ACTIVE
                    else Bot.Status.PAUSED),
            demo_since=timezone.now(),
            **{k: Decimal(str(v)) for k, v in risk.items()
               if v is not None and k != "max_hold_minutes"},
            **({"max_hold_minutes": int(risk["max_hold_minutes"])}
               if risk.get("max_hold_minutes") else {}),
        )
        try:
            with transaction.atomic():
                entry = Entry.objects.create(competition=c, user=user, bot=bot,
                                             nickname=nickname,
                                             reveal_strategy=bool(data.get("reveal_strategy")))
        except IntegrityError as exc:  # lost a race with a simultaneous join
            raise CompetitionError("Already entered, or that nickname is taken.",
                                   "duplicate") from exc
    return entry


def leave(entry: Entry) -> None:
    if phase_now(entry.competition) != Competition.Phase.UPCOMING:
        raise CompetitionError("You can only leave before the competition starts.", "started")
    bot = entry.bot
    entry.delete()
    bot.delete()


def _score(entry: Entry, c: Competition) -> dict[str, Any]:
    snaps = list(EquitySnapshot.objects.filter(bot=entry.bot, taken_at__gte=c.starts_at,
                                               taken_at__lte=c.ends_at)
                 .order_by("taken_at").values_list("equity", flat=True))
    start = c.starting_balance
    equity = snaps[-1] if snaps else start
    peak, max_dd = start, ZERO
    for e in snaps:
        peak = max(peak, e)
        if peak > 0:
            max_dd = max(max_dd, (peak - e) / peak * 100)
    ret = (equity - start) / start * 100 if start else ZERO
    trades = Trade.objects.filter(bot=entry.bot, executed_at__gte=c.starts_at,
                                  executed_at__lte=c.ends_at).count()
    score = ret if c.metric == Competition.Metric.RETURN else ret / max(max_dd, Decimal("0.5"))
    bot = entry.bot
    return {
        "entry_id": str(entry.id), "nickname": entry.nickname,
        "strategy": (bot.strategy_key if entry.reveal_strategy else None),
        "symbol": bot.symbol, "interval": bot.interval,
        "return_pct": str(ret.quantize(Decimal("0.01"))),
        "max_drawdown_pct": str(max_dd.quantize(Decimal("0.01"))),
        "trades": trades, "qualified": trades >= c.min_trades,
        "score": float(score), "status": bot.status,
    }


def standings(c: Competition) -> list[dict[str, Any]]:
    if c.phase == Competition.Phase.FINISHED and c.final_standings:
        return c.final_standings
    rows = [_score(e, c) for e in c.entries.select_related("bot")]
    rows.sort(key=lambda r: (r["qualified"], r["score"], -float(r["max_drawdown_pct"])),
              reverse=True)
    rank = 0
    for r in rows:
        if r["qualified"]:
            rank += 1
            r["rank"] = rank
        else:
            r["rank"] = None
    return rows


def advance(c: Competition) -> str | None:
    """Move a competition to its current phase. Returns the new phase if it changed."""
    from notifications.models import Kind
    from notifications.services import notify

    target = phase_now(c)
    if target == c.phase:
        return None
    if target == Competition.Phase.ACTIVE:
        bots = Bot.objects.filter(competition_entry__competition=c, status=Bot.Status.PAUSED)
        bots.update(status=Bot.Status.RUNNING)
        for e in c.entries.select_related("user"):
            notify(e.user, Kind.SYSTEM, f"{c.name} has started",
                   f"Your bot {e.nickname} is trading. Good luck!",
                   data={"competition_id": str(c.id)})
    if target == Competition.Phase.FINISHED:
        from bots.engine import liquidate_bot_sync

        for e in c.entries.select_related("bot"):
            if e.bot.status in (Bot.Status.RUNNING, Bot.Status.PAUSED):
                liquidate_bot_sync(e.bot_id, reason=f"{c.name} ended; position closed")
        rows = standings(c)  # computed fresh (final_standings is still empty), then frozen
        c.final_standings = rows
        ranks = {r["entry_id"]: r["rank"] for r in rows}
        for e in c.entries.select_related("user"):
            e.final_rank = ranks.get(str(e.id))
            e.save(update_fields=["final_rank"])
            place = f"#{e.final_rank} of {len(rows)}" if e.final_rank else "unranked"
            notify(e.user, Kind.SYSTEM, f"{c.name} has finished",
                   f"{e.nickname} finished {place}.", data={"competition_id": str(c.id)})
    c.phase = target
    c.save(update_fields=["phase", "final_standings"])
    return target
