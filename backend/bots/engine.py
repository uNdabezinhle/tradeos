"""
Bot tick loop — the critical path.

Ordering (doc 03):
  lock → adapter → forced_exit → strategy → risk check → place_order
  → record trade → equity snapshot → publish

ORM stays on the calling thread (Celery/Django). Only venue I/O uses asyncio
so SQLite does not deadlock under sync_to_async thread hops.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import logging
from decimal import ROUND_DOWN, Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from bots.exits import mark_ladder_step, update_and_fields
from bots.models import Bot, EquitySnapshot, Position, RiskRejection, Trade
from bots.risk import (
    ENTRY_INTENTS,
    Intent,
    RiskContext,
    RiskManager,
    Signal,
    decide,
    flip_after_exit,
)
from bots.strategies import Candle as StrategyCandle
from bots.strategies import get_strategy
from brokers.base import BrokerError, OrderSide
from brokers.registry import build_adapter

logger = logging.getLogger("bots.engine")

risk_manager = RiskManager()


def client_order_id(bot_id, intent: str, candle_ts: int) -> str:
    """Deterministic ID so retries cannot double-fill (ADR-004, FR-032)."""
    raw = f"{bot_id}:{intent}:{candle_ts}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _position_for(bot: Bot) -> Position:
    pos, _ = Position.objects.get_or_create(
        bot=bot, symbol=bot.symbol, defaults={"quantity": Decimal("0")}
    )
    return pos


def _equity(bot: Bot, pos: Position, mark: Decimal) -> Decimal:
    """Allocation + realised + unrealised. Negative quantity (a short) gains as
    the mark falls below the entry."""
    unrealised = Decimal("0")
    if pos.quantity != 0 and pos.average_entry > 0:
        unrealised = (mark - pos.average_entry) * pos.quantity
    return bot.allocation + unrealised + pos.realised_pnl


ORDER_SIDE = {
    Intent.ENTER_LONG: OrderSide.BUY,
    Intent.EXIT_LONG: OrderSide.SELL,
    Intent.ENTER_SHORT: OrderSide.SELL,
    Intent.EXIT_SHORT: OrderSide.BUY,
}

FUNDING_PERIOD_SECONDS = 8 * 3600


def _hold_fields(bot: Bot, pos: Position) -> dict[str, int | None]:
    held = None
    if pos.quantity != 0 and pos.opened_at is not None:
        held = int((timezone.now() - pos.opened_at).total_seconds())
    return {
        "held_seconds": held,
        "max_hold_seconds": bot.max_hold_minutes * 60 if bot.max_hold_minutes else None,
    }


# Intervals short enough that waiting for the next candle to check exits is
# too slow: their stop-loss / take-profit / max hold are also checked on the
# live price every few seconds (bots.tasks.fast_risk_checks).
FAST_RISK_INTERVALS = {"1m", "5m"}


def _exit_quantity(pos: Position, decision) -> Decimal:
    """Whole position, or the ladder step's share of it."""
    qty = abs(pos.quantity)
    frac = getattr(decision, "exit_fraction", Decimal("1"))
    if frac >= 1:
        return qty
    return (qty * frac).quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)


def _step_tag(decision) -> str:
    step = getattr(decision, "ladder_step", None)
    return f"-tp{step}" if step is not None else ""


def run_risk_check_sync(bot_id) -> dict[str, Any]:
    """Between-candle protection for scalping bots: check only the forced exits
    (stop-loss, take-profit, liquidation guard, max hold) on the live price and
    close the position if one fires. Strategy entries still wait for candles."""
    try:
        bot = Bot.objects.get(id=bot_id)
    except Bot.DoesNotExist:
        return {"ok": False, "error": "bot_not_found"}
    if bot.status != Bot.Status.RUNNING:
        return {"ok": False, "error": "not_running"}
    pos = _position_for(bot)
    if pos.quantity == 0:
        return {"ok": True, "exit": False}
    try:
        adapter = _build_adapter_for_bot(bot)
        quote = _await(adapter, adapter.get_quote(bot.symbol))
    except Exception as exc:  # transient venue issue: the next check retries
        return {"ok": False, "error": str(exc)[:200]}
    mark = quote.mid
    equity = _equity(bot, pos, mark)
    peak = max(bot.peak_equity or Decimal("0"), equity)
    ctx = RiskContext(
        allocation=bot.allocation, cash=bot.allocation, position_quantity=pos.quantity,
        average_entry=pos.average_entry, mark_price=mark, peak_equity=peak, equity=equity,
        max_position_pct=bot.max_position_pct, stop_loss_pct=bot.stop_loss_pct,
        take_profit_pct=bot.take_profit_pct, max_drawdown_pct=bot.max_drawdown_pct,
        leverage=bot.leverage or Decimal("1"), **_hold_fields(bot, pos),
        **update_and_fields(bot, pos, mark),
    )
    decision = risk_manager.forced_exit(ctx)
    if decision is None:
        return {"ok": True, "exit": False, "mark": str(mark)}

    extra = {}
    if getattr(adapter, "supports_reduce_only", False):
        extra["reduce_only"] = True
    bucket = int(timezone.now().timestamp()) // 10
    coid = client_order_id(bot.id, f"{decision.intent.value}-risk{_step_tag(decision)}", bucket)
    try:
        order = _await(adapter, adapter.place_order(
            symbol=bot.symbol, side=ORDER_SIDE[decision.intent],
            quantity=_exit_quantity(pos, decision), client_order_id=coid, **extra,
        ))
    except BrokerError as exc:
        bot.last_error = str(exc)[:2000]
        bot.save(update_fields=["last_error", "updated_at"])
        return {"ok": False, "error": str(exc)}
    _apply_fill(bot, pos, order, decision.reason)
    pos = _position_for(bot)
    mark_ladder_step(pos, decision.ladder_step)
    equity = _equity(bot, pos, mark)
    _snapshot(bot, equity, mark)
    bot.peak_equity = max(peak, equity)
    bot.save(update_fields=["peak_equity", "updated_at"])
    result = {
        "ok": True, "exit": True, "bot_id": str(bot.id), "intent": decision.intent.value,
        "allowed": True, "reason": decision.reason, "equity": str(equity), "mark": str(mark),
        "position": str(pos.quantity),
        "fill": {"client_order_id": order.client_order_id, "price": str(order.price),
                 "quantity": str(order.quantity), "side": order.side.value,
                 "intent": decision.intent.value},
    }
    _publish_tick(bot, result)
    return result


def _sync_exchange_closes(bot: Bot, pos: Position, adapter) -> dict[str, Any] | None:
    """Book a position the exchange closed on its own (our protective stop, or a
    liquidation) before deciding anything, so an "exit" can't open a reverse
    position. Returns a result dict to stop the tick when the books can't be
    squared automatically."""
    if pos.quantity == 0:
        return None
    try:
        venue_qty = _await(adapter, adapter.position_amount(bot.symbol))
    except BrokerError as exc:
        logger.warning("Position check failed for %s: %s", bot.id, exc)
        return None
    if venue_qty != 0:
        return None
    try:
        fill = _await(adapter, adapter.last_close_fill(bot.symbol, pos.quantity))
    except BrokerError:
        fill = None
    if fill is None:
        bot.status = Bot.Status.ERROR
        bot.last_error = (
            "The exchange shows no open position but TRADΞOS does, and the closing trade "
            "couldn't be found. Bot stopped for review."
        )
        bot.save(update_fields=["status", "last_error", "updated_at"])
        return {"ok": False, "error": "position_mismatch"}
    _apply_fill(bot, pos, fill, "Exchange-side stop filled on the venue")
    return None


def _apply_funding(bot: Bot, pos: Position, adapter, mark: Decimal) -> Decimal:
    """Simulated perpetual funding since the last tick (shadow futures only).

    Longs pay and shorts receive when the rate is positive. Accrued pro rata
    from the venue's current rate rather than at the 8-hourly settlement, so
    equity moves smoothly. Returns the amount booked (negative = paid).
    """
    rate_fn = getattr(adapter, "get_funding_rate", None)
    if pos.quantity == 0 or rate_fn is None or bot.last_tick_at is None:
        return Decimal("0")
    elapsed = Decimal(str((timezone.now() - bot.last_tick_at).total_seconds()))
    if elapsed <= 0:
        return Decimal("0")
    elapsed = min(elapsed, Decimal(FUNDING_PERIOD_SECONDS))  # cap after downtime
    try:
        rate = _await(adapter, rate_fn(bot.symbol))
    except BrokerError:
        return Decimal("0")
    amount = -(pos.quantity * mark) * rate * elapsed / Decimal(FUNDING_PERIOD_SECONDS)
    amount = amount.quantize(Decimal("0.00000001"))
    if amount:
        with transaction.atomic():
            locked = Position.objects.select_for_update().get(pk=pos.pk)
            locked.realised_pnl += amount
            locked.funding_pnl += amount
            locked.save(update_fields=["realised_pnl", "funding_pnl", "updated_at"])
    return amount


# Seconds per candle; kept here (not imported from tasks) to avoid a cycle.
CANDLE_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}


def closed_candles(candles: list, interval: str, now_ts: int) -> list:
    """Drop a trailing candle that hasn't closed yet.

    Venues such as Binance return the current, still-forming bar last. Its
    close moves until the period ends, so a strategy evaluated on it can fire a
    signal that disappears by the close, and that no backtest (which only sees
    closed bars) would ever take. Evaluating on closed bars only keeps shadow
    and backtest on the same data.
    """
    step = CANDLE_SECONDS.get(interval, 3600)
    if candles and candles[-1].ts + step > now_ts:
        return candles[:-1]
    return candles


def _await(adapter, coro):
    """Run one adapter coroutine from sync code.

    Each call gets a fresh event loop (asyncio.run), so the adapter's pooled
    HTTP client must be closed inside that same loop. Otherwise the next call
    reuses connections bound to a closed loop and fails with
    "RuntimeError: Event loop is closed" (seen with real venues; PaperBroker
    has no client so tests never hit it).
    """

    async def _run():
        try:
            return await coro
        finally:
            aclose = getattr(adapter, "aclose", None)
            if callable(aclose):
                result = aclose()
                if inspect.isawaitable(result):
                    await result

    return asyncio.run(_run())


def _fx_zar(symbol: str, mode: str) -> Decimal | None:
    """Rand per unit of the pair's quote currency, recorded on live fills for
    tax reports. Never fails a fill: unknown → None."""
    from tax.fx import zar_per_quote

    if mode != Bot.ExecutionMode.LIVE:
        return None
    try:
        return zar_per_quote(symbol)
    except Exception:
        logger.debug("No ZAR rate for %s", symbol, exc_info=True)
        return None


def _apply_fill(bot: Bot, pos: Position, order, reason: str) -> None:
    if Trade.objects.filter(client_order_id=order.client_order_id).exists():
        return

    Trade.objects.create(
        bot=bot,
        symbol=order.symbol,
        side=order.side.value,
        quantity=order.quantity,
        price=order.price,
        fee=order.fee,
        fee_asset=order.fee_asset,
        client_order_id=order.client_order_id,
        signal_reason=reason,
        execution_mode=bot.execution_mode,
        executed_at=timezone.now(),
        fx_zar=_fx_zar(order.symbol, bot.execution_mode),
    )

    with transaction.atomic():
        pos = Position.objects.select_for_update().get(pk=pos.pk)
        signed = order.quantity if order.side == OrderSide.BUY else -order.quantity
        old = pos.quantity
        if old == 0 or (old > 0) == (signed > 0):
            # Opening or adding (long buy / short sell): blend the entry price.
            from bots.exits import grow_on_add, reset_on_open

            if old == 0:
                pos.opened_at = timezone.now()
                reset_on_open(pos, order.price, order.quantity)
            else:
                grow_on_add(pos, order.quantity)
            new_qty = old + signed
            pos.average_entry = (
                pos.average_entry * abs(old) + order.price * order.quantity
            ) / abs(new_qty)
            pos.quantity = new_qty
            pos.realised_pnl -= order.fee
        else:
            # Reducing: realise PnL on the closed part (sign flips it for shorts).
            closed = min(abs(old), order.quantity)
            direction = Decimal("1") if old > 0 else Decimal("-1")
            if pos.average_entry > 0:
                pos.realised_pnl += (order.price - pos.average_entry) * closed * direction
            pos.realised_pnl -= order.fee
            remainder = order.quantity - closed
            pos.quantity = old + (closed if old < 0 else -closed)
            if remainder > 0:  # crossed through flat: the rest opens the other side
                from bots.exits import reset_on_open

                pos.quantity = remainder if signed > 0 else -remainder
                pos.average_entry = order.price
                pos.opened_at = timezone.now()
                reset_on_open(pos, order.price, remainder)
            elif pos.quantity == 0:
                pos.average_entry = Decimal("0")
                pos.opened_at = None
                pos.extreme_price = None
                pos.exit_state = {}
        pos.save()

    if bot.source_listing_id:
        from marketplace.services import accrue_commission

        accrue_commission(bot, pos)


def _run_grid_tick(bot: Bot, adapter, pos: Position, ctx: RiskContext, mark: Decimal,
                   peak: Decimal, candle_ts: int, funding) -> dict[str, Any]:
    """Grid bots (bots/grid.py): one lot per line, partial sells. Stop-loss /
    take-profit were checked before we got here; the drawdown limit and the
    account risk guard block buys only."""
    from bots import grid
    from bots.guard import entry_block_reason

    state = dict(bot.strategy_state or {})
    equity = _equity(bot, pos, mark)
    result: dict[str, Any] = {
        "ok": True, "bot_id": str(bot.id), "intent": Intent.HOLD.value, "allowed": True,
        "reason": "Grid: no line crossed", "equity": str(equity), "mark": str(mark),
        "candle_ts": candle_ts,
    }
    if funding:
        result["funding"] = str(funding)
    if state.get("last_candle_ts") == candle_ts:
        result["reason"] = "Grid: candle already processed"
        _touch_bot(bot, peak)
        return result

    params = bot.strategy_params or {}
    budget = bot.allocation * bot.max_position_pct / Decimal("100")
    gate = risk_manager.check_entry(ctx, Signal(Intent.ENTER_LONG, Decimal("1"), "grid"))
    buy_cap = gate.size_pct * bot.allocation if gate.allowed else Decimal("0")
    blocked = None if gate.allowed else gate.reason
    levels = int(params.get("levels", 10)) or 1
    guard = entry_block_reason(bot, budget / levels)
    if guard:
        blocked = guard
        result["guard"] = guard

    res = grid.step(params=params, state=state, mark=mark, position_qty=pos.quantity,
                    budget=budget, buy_cap=buy_cap, buys_blocked=blocked)
    fills = []
    for action in res.actions:
        intent = Intent.ENTER_LONG if action.side == "buy" else Intent.EXIT_LONG
        coid = client_order_id(bot.id, f"grid-{action.side}", candle_ts)
        try:
            extra = {}
            if getattr(adapter, "supports_reduce_only", False):
                extra["reduce_only"] = action.side == "sell"
            order = _await(adapter, adapter.place_order(
                symbol=bot.symbol, side=ORDER_SIDE[intent], quantity=action.quantity,
                client_order_id=coid, **extra))
        except BrokerError as exc:
            bot.last_error = str(exc)[:2000]
            bot.status = Bot.Status.ERROR
            bot.save(update_fields=["last_error", "status", "updated_at"])
            return {"ok": False, "error": str(exc), "retryable": exc.retryable}
        _apply_fill(bot, pos, order, action.reason)
        pos = _position_for(bot)
        fills.append({"client_order_id": order.client_order_id, "price": str(order.price),
                      "quantity": str(order.quantity), "side": order.side.value})
        result.update({"intent": intent.value, "reason": action.reason})
    if blocked and not res.actions and res.state.get("blocked"):
        RiskRejection.objects.create(bot=bot, reason=blocked[:255], detail=result)
        res.state.pop("blocked", None)

    state = res.state
    state["last_candle_ts"] = candle_ts
    bot.strategy_state = state
    bot.save(update_fields=["strategy_state", "updated_at"])
    equity = _equity(bot, pos, mark)
    result["equity"] = str(equity)
    if fills:
        result["fills"] = fills
        result["fill"] = fills[-1]
    result["position"] = str(pos.quantity)
    result["grid"] = grid.describe(state, params)
    _snapshot(bot, equity, mark)
    _touch_bot(bot, max(peak, equity))
    _publish_tick(bot, result)
    return result


# Webhook actions → the intents they ask for, given the current position.
def _webhook_intents(action: str, qty: Decimal, allow_short: bool) -> list[Intent] | str:
    if action in ("buy", "long"):
        if qty < 0:
            return [Intent.EXIT_SHORT, Intent.ENTER_LONG]
        return [Intent.ENTER_LONG]
    if action in ("short",):
        if not allow_short:
            return "Short alerts need a bot with shorts enabled on a futures venue."
        if qty > 0:
            return [Intent.EXIT_LONG, Intent.ENTER_SHORT]
        return [Intent.ENTER_SHORT]
    if action == "sell":
        if qty > 0:
            return [Intent.EXIT_LONG]
        if qty == 0 and allow_short:
            return [Intent.ENTER_SHORT]
        return "Nothing to sell."
    if action == "cover":
        return [Intent.EXIT_SHORT] if qty < 0 else "No short position to cover."
    if action in ("exit", "close", "flat"):
        if qty > 0:
            return [Intent.EXIT_LONG]
        if qty < 0:
            return [Intent.EXIT_SHORT]
        return "Already flat."
    return f"Unknown action {action!r}."


def run_signal_sync(signal_id) -> dict[str, Any]:
    """Execute one TradingView alert for its bot: same risk checks, guard and
    order path as a tick, with an order id unique to the alert."""
    from bots.guard import entry_block_reason
    from bots.models import WebhookSignal

    sig = WebhookSignal.objects.select_related("bot").filter(pk=signal_id).first()
    if sig is None:
        return {"ok": False, "error": "signal_not_found"}
    if sig.status != WebhookSignal.Status.RECEIVED:
        return {"ok": True, "status": sig.status}
    bot = sig.bot

    def finish(status: str, detail: str, **extra) -> dict[str, Any]:
        sig.status = status
        sig.detail = detail[:255]
        sig.save(update_fields=["status", "detail"])
        return {"ok": status == WebhookSignal.Status.EXECUTED, "status": status,
                "detail": detail, **extra}

    if bot.status != Bot.Status.RUNNING:
        return finish(WebhookSignal.Status.IGNORED, f"Bot is {bot.status}; start it to trade alerts.")
    try:
        adapter = _build_adapter_for_bot(bot)
        quote = _await(adapter, adapter.get_quote(bot.symbol))
    except Exception as exc:
        return finish(WebhookSignal.Status.FAILED, f"Venue error: {exc}")
    mark = quote.mid
    pos = _position_for(bot)
    allow_short = bool(bot.allow_short)
    plan = _webhook_intents(sig.action, pos.quantity, allow_short)
    if isinstance(plan, str):
        return finish(WebhookSignal.Status.IGNORED, plan)

    size = sig.payload.get("size_pct") if isinstance(sig.payload, dict) else None
    confidence = Decimal("1")
    if size not in (None, ""):
        try:
            confidence = max(Decimal("0.01"), min(Decimal("1"), Decimal(str(size)) / 100))
        except Exception:
            pass
    reason = f"TradingView alert: {sig.action}"
    note = str((sig.payload or {}).get("comment") or "")[:80] if isinstance(sig.payload, dict) else ""
    if note:
        reason += f" ({note})"

    fills = []
    for intent in plan:
        equity = _equity(bot, pos, mark)
        peak = max(bot.peak_equity or Decimal("0"), equity)
        ctx = RiskContext(
            allocation=bot.allocation, cash=bot.allocation, position_quantity=pos.quantity,
            average_entry=pos.average_entry, mark_price=mark,
            peak_equity=peak if peak > 0 else equity, equity=equity,
            max_position_pct=bot.max_position_pct, stop_loss_pct=bot.stop_loss_pct,
            take_profit_pct=bot.take_profit_pct, max_drawdown_pct=bot.max_drawdown_pct,
            leverage=bot.leverage or Decimal("1"), **_hold_fields(bot, pos),
            **update_and_fields(bot, pos, mark),
        )
        decision = risk_manager.check_entry(ctx, Signal(intent, confidence, reason))
        if not decision.allowed:
            RiskRejection.objects.create(bot=bot, reason=decision.reason[:255],
                                         detail={"webhook_signal": str(sig.id)})
            if fills:
                break
            return finish(WebhookSignal.Status.REJECTED, decision.reason)
        if intent in ENTRY_INTENTS:
            notional = bot.allocation * decision.size_pct
            blocked = entry_block_reason(bot, notional)
            if blocked:
                RiskRejection.objects.create(bot=bot, reason=blocked[:255],
                                             detail={"webhook_signal": str(sig.id)})
                if fills:
                    break
                return finish(WebhookSignal.Status.REJECTED, blocked)
            quantity = notional / mark if mark > 0 else Decimal("0")
        else:
            quantity = abs(pos.quantity)
        if quantity <= 0:
            break
        coid = client_order_id(bot.id, f"wh-{intent.value}", int(sig.created_at.timestamp() * 1000))
        try:
            extra = {}
            if getattr(adapter, "supports_reduce_only", False):
                extra["reduce_only"] = intent not in ENTRY_INTENTS
            order = _await(adapter, adapter.place_order(
                symbol=bot.symbol, side=ORDER_SIDE[intent], quantity=quantity,
                client_order_id=coid, **extra))
        except BrokerError as exc:
            return finish(WebhookSignal.Status.FAILED, f"Order failed: {exc}")
        _apply_fill(bot, pos, order, reason)
        pos = _position_for(bot)
        fills.append({"side": order.side.value, "quantity": str(order.quantity),
                      "price": str(order.price)})
    equity = _equity(bot, pos, mark)
    _snapshot(bot, equity, mark)
    _touch_bot(bot, max(bot.peak_equity or Decimal("0"), equity))
    _publish_tick(bot, {"intent": plan[-1].value, "allowed": True, "reason": reason,
                        "equity": str(equity), "mark": str(mark), "fills": fills,
                        "position": str(pos.quantity)})
    if not fills:
        return finish(WebhookSignal.Status.IGNORED, "Nothing to do at this size.")
    return finish(WebhookSignal.Status.EXECUTED,
                  ", ".join(f"{f['side']} {f['quantity']} @ {f['price']}" for f in fills),
                  fills=fills)


def _snapshot(bot: Bot, equity: Decimal, mark: Decimal) -> None:
    EquitySnapshot.objects.create(
        bot=bot,
        equity=equity,
        cash=bot.allocation,
        mark_price=mark,
        taken_at=timezone.now(),
    )


def _touch_bot(bot: Bot, peak: Decimal, *, clear_error: bool = True) -> None:
    bot.peak_equity = peak
    bot.last_tick_at = timezone.now()
    if clear_error:
        bot.last_error = ""
        bot.save(update_fields=["peak_equity", "last_tick_at", "last_error", "updated_at"])
    else:
        bot.save(update_fields=["peak_equity", "last_tick_at", "updated_at"])


def run_tick_sync(bot_id) -> dict[str, Any]:
    """Synchronous tick entry for Celery / views / tests.

    After a live bot's tick, its probation is checked: a drawdown since
    promotion beyond the limit liquidates it and sends it back to demo.
    """
    result = _run_tick(bot_id)
    try:
        from bots.graduation import check_live_probation

        probation = check_live_probation(bot_id)
    except Exception as exc:  # never let the check break a tick
        logger.warning("Probation check failed for %s: %s", bot_id, exc)
        probation = None
    if probation:
        result = {**result, "probation": probation}
    try:
        from bots.guard import check_after_tick

        tripped = check_after_tick(bot_id, force=bool(result.get("fills") or result.get("fill")))
    except Exception as exc:
        logger.warning("Account risk guard check failed for %s: %s", bot_id, exc)
        tripped = None
    if tripped:
        result = {**result, "risk_guard": tripped}
    return result


def _run_tick(bot_id) -> dict[str, Any]:
    try:
        bot = Bot.objects.get(id=bot_id)
    except Bot.DoesNotExist:
        return {"ok": False, "error": "bot_not_found"}

    if bot.status != Bot.Status.RUNNING:
        return {"ok": False, "error": "not_running", "status": bot.status}

    try:
        adapter = _build_adapter_for_bot(bot)
    except Exception as exc:
        bot.last_error = str(exc)[:2000]
        bot.status = Bot.Status.ERROR
        bot.save(update_fields=["last_error", "status", "updated_at"])
        return {"ok": False, "error": str(exc)}

    try:
        candles = _await(adapter, adapter.get_candles(bot.symbol, bot.interval, limit=220))
        quote = _await(adapter, adapter.get_quote(bot.symbol))
    except BrokerError as exc:
        bot.last_error = str(exc)[:2000]
        bot.status = Bot.Status.ERROR
        bot.save(update_fields=["last_error", "status", "updated_at"])
        return {"ok": False, "error": str(exc), "retryable": exc.retryable}

    candles = closed_candles(candles, bot.interval, int(timezone.now().timestamp()))
    if not candles:
        return {"ok": False, "error": "no_candles"}

    mark = quote.mid
    candle_ts = candles[-1].ts
    pos = _position_for(bot)
    if bot.execution_mode == Bot.ExecutionMode.LIVE and hasattr(adapter, "position_amount"):
        synced = _sync_exchange_closes(bot, pos, adapter)
        if synced is not None:
            return synced
        pos = _position_for(bot)
    funding = _apply_funding(bot, pos, adapter, mark)
    if funding:
        pos = _position_for(bot)

    equity = _equity(bot, pos, mark)
    peak = max(bot.peak_equity or Decimal("0"), equity)

    ctx = RiskContext(
        allocation=bot.allocation,
        cash=bot.allocation,
        position_quantity=pos.quantity,
        average_entry=pos.average_entry,
        mark_price=mark,
        peak_equity=peak if peak > 0 else equity,
        equity=equity,
        max_position_pct=bot.max_position_pct,
        stop_loss_pct=bot.stop_loss_pct,
        take_profit_pct=bot.take_profit_pct,
        max_drawdown_pct=bot.max_drawdown_pct,
        leverage=bot.leverage or Decimal("1"),
        **_hold_fields(bot, pos),
        **update_and_fields(bot, pos, mark),
    )

    strategy = get_strategy(bot.strategy_key)
    if getattr(strategy, "uses_own_engine", False) and risk_manager.forced_exit(ctx) is None:
        return _run_grid_tick(bot, adapter, pos, ctx, mark, peak, candle_ts, funding)
    strat_candles = [
        StrategyCandle(c.open, c.high, c.low, c.close, c.volume, c.ts) for c in candles
    ]
    params = bot.strategy_params or {}
    signal: Signal = strategy.evaluate(strat_candles, params)
    allow_short = bool(bot.allow_short and strategy.supports_short)
    short_signal = (
        strategy.evaluate_short(strat_candles, params)
        if (allow_short or pos.quantity < 0) and strategy.supports_short
        else None
    )
    decision = decide(risk_manager, ctx, signal, short_signal, allow_short)

    result: dict[str, Any] = {
        "ok": True,
        "bot_id": str(bot.id),
        "intent": decision.intent.value,
        "allowed": decision.allowed,
        "reason": decision.reason,
        "equity": str(equity),
        "mark": str(mark),
        "candle_ts": candle_ts,
    }
    if funding:
        result["funding"] = str(funding)

    if not decision.allowed:
        RiskRejection.objects.create(
            bot=bot, reason=decision.reason[:255], detail=result
        )
        _snapshot(bot, equity, mark)
        _touch_bot(bot, peak)
        _publish_tick(bot, result)
        return result

    fills = []
    for _ in range(2):  # at most: exit, then open the opposite side
        if decision.intent == Intent.HOLD or not decision.allowed:
            break
        if decision.intent in ENTRY_INTENTS:
            notional = bot.allocation * decision.size_pct
            from bots.guard import entry_block_reason

            blocked = entry_block_reason(bot, notional)
            if blocked:
                RiskRejection.objects.create(bot=bot, reason=blocked[:255], detail=result)
                result["guard"] = blocked
                break
            if mark <= 0 or notional <= 0:
                RiskRejection.objects.create(
                    bot=bot, reason="Zero size after risk sizing", detail=result
                )
                break
            quantity = notional / mark
        else:
            quantity = _exit_quantity(pos, decision)
        if quantity <= 0:
            break

        coid = client_order_id(bot.id, f"{decision.intent.value}{_step_tag(decision)}",
                               candle_ts)
        try:
            extra = {}
            if getattr(adapter, "supports_reduce_only", False):
                extra["reduce_only"] = decision.intent not in ENTRY_INTENTS
            order = _await(
                adapter,
                adapter.place_order(
                    symbol=bot.symbol,
                    side=ORDER_SIDE[decision.intent],
                    quantity=quantity,
                    client_order_id=coid,
                    **extra,
                ),
            )
        except BrokerError as exc:
            bot.last_error = str(exc)[:2000]
            bot.status = Bot.Status.ERROR
            bot.save(update_fields=["last_error", "status", "updated_at"])
            return {"ok": False, "error": str(exc), "retryable": exc.retryable}

        _apply_fill(bot, pos, order, decision.reason)
        pos = _position_for(bot)
        mark_ladder_step(pos, decision.ladder_step)
        fills.append({
            "client_order_id": order.client_order_id,
            "price": str(order.price),
            "quantity": str(order.quantity),
            "side": order.side.value,
            "intent": decision.intent.value,
        })
        exited = decision.intent
        if decision.override or not flip_after_exit(exited, signal, short_signal, allow_short):
            break
        equity = _equity(bot, pos, mark)
        ctx.position_quantity = pos.quantity
        ctx.average_entry = pos.average_entry
        ctx.equity = equity
        decision = decide(risk_manager, ctx, signal, short_signal, allow_short)
        result["flip"] = {"intent": decision.intent.value, "allowed": decision.allowed,
                          "reason": decision.reason}

    equity = _equity(bot, pos, mark)
    peak = max(peak, equity)
    _snapshot(bot, equity, mark)
    _touch_bot(bot, peak)
    if fills:
        result["fill"] = fills[0]
        if len(fills) > 1:
            result["fills"] = fills
    result["equity"] = str(equity)
    result["position"] = str(pos.quantity)
    _publish_tick(bot, result)
    return result


def _build_adapter_for_bot(bot: Bot):
    """Resolve adapter; for LIVE, decrypt credentials after gates."""
    if bot.execution_mode != Bot.ExecutionMode.LIVE:
        from bots.venues import data_adapter

        return data_adapter(bot.venue, bot.owner_id, bot.execution_mode)

    from accounts.crypto import decrypt_credentials
    from bots.live_gates import assert_live_bot_ready

    cred = assert_live_bot_ready(bot.owner, bot)
    secrets = decrypt_credentials(bytes(cred.ciphertext))
    from django.utils import timezone as dj_tz

    cred.last_used_at = dj_tz.now()
    cred.save(update_fields=["last_used_at"])
    return build_adapter(
        bot.venue,
        "live",
        api_key=secrets["api_key"],
        api_secret=secrets["api_secret"],
        extra=secrets.get("extra"),
        leverage=bot.leverage,
        stop_loss_pct=bot.stop_loss_pct,
    )


def _public_reason(bot: Bot, reason: str) -> str:
    if not bot.source_listing_id:
        return reason
    from marketplace.services import redact_reason, strategy_hidden

    return redact_reason(reason) if strategy_hidden(bot) else reason


def _publish_tick(bot: Bot, result: dict[str, Any]) -> None:
    """Thin WebSocket notification — client refetches REST (ADR-007)."""
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        if layer is None:
            return
        frame = {
            "type": "bot.tick",
            "bot_id": str(bot.id),
            "ts": int(timezone.now().timestamp()),
            "equity": result.get("equity"),
            "mark": result.get("mark"),
            "intent": result.get("intent"),
            "allowed": result.get("allowed"),
            "reason": _public_reason(bot, result.get("reason") or "")[:200],
            "candle_ts": result.get("candle_ts"),
        }
        if result.get("fill"):
            frame["fill"] = result["fill"]
        if result.get("fills"):
            frame["fills"] = result["fills"]
        if result.get("position") is not None:
            frame["position"] = result["position"]
        async_to_sync(layer.group_send)(f"user_{bot.owner_id}", frame)
    except Exception:
        logger.debug("WS publish skipped", exc_info=True)


def liquidate_bot_sync(bot_id, reason: str = "Manual liquidation — full exit at market",
                       ) -> dict[str, Any]:
    """Close the entire position at market and stop the bot (FR-027)."""
    try:
        bot = Bot.objects.get(id=bot_id)
    except Bot.DoesNotExist:
        return {"ok": False, "error": "bot_not_found"}

    bot.status = Bot.Status.LIQUIDATING
    bot.save(update_fields=["status", "updated_at"])

    try:
        adapter = _build_adapter_for_bot(bot)
    except Exception as exc:
        bot.last_error = f"Liquidation failed: {exc}"[:2000]
        bot.status = Bot.Status.ERROR
        bot.save(update_fields=["last_error", "status", "updated_at"])
        return {"ok": False, "error": str(exc)}
    pos = _position_for(bot)
    result: dict[str, Any] = {"ok": True, "bot_id": str(bot.id), "liquidated": False}

    if pos.quantity != 0:
        side = OrderSide.SELL if pos.quantity > 0 else OrderSide.BUY
        try:
            quote = _await(adapter, adapter.get_quote(bot.symbol))
            candles = _await(adapter, adapter.get_candles(bot.symbol, bot.interval, limit=2))
            candle_ts = candles[-1].ts if candles else int(timezone.now().timestamp())
            symbols = _await(adapter, adapter.get_symbols())
            spec = next((s for s in symbols if s.symbol == bot.symbol), None)
            qty = abs(pos.quantity)
            if spec is not None:
                steps = (qty / spec.step_size).to_integral_value(rounding=ROUND_DOWN)
                qty = steps * spec.step_size
                if qty < spec.min_quantity:
                    pos.quantity = Decimal("0")
                    pos.average_entry = Decimal("0")
                    pos.save(update_fields=["quantity", "average_entry", "updated_at"])
                    qty = Decimal("0")
            if qty > 0:
                coid = client_order_id(bot.id, "liquidate", candle_ts)
                order = _await(
                    adapter,
                    adapter.place_order(
                        symbol=bot.symbol,
                        side=side,
                        quantity=qty,
                        client_order_id=coid,
                    )
                )
                _apply_fill(bot, pos, order, reason)
                pos = _position_for(bot)
                if pos.quantity != 0 and (
                    spec is None or abs(pos.quantity) < spec.min_quantity
                ):
                    pos.quantity = Decimal("0")
                    pos.average_entry = Decimal("0")
                    pos.save(update_fields=["quantity", "average_entry", "updated_at"])
                result["liquidated"] = True
                result["fill"] = {
                    "client_order_id": order.client_order_id,
                    "price": str(order.price),
                    "quantity": str(order.quantity),
                }
                mark = quote.mid
                pos = _position_for(bot)
                equity = _equity(bot, pos, mark)
                _snapshot(bot, equity, mark)
        except BrokerError as exc:
            bot.last_error = f"Liquidation failed: {exc}"[:2000]
            bot.status = Bot.Status.ERROR
            bot.save(update_fields=["last_error", "status", "updated_at"])
            return {"ok": False, "error": str(exc), "retryable": exc.retryable}

    bot.status = Bot.Status.STOPPED
    bot.save(update_fields=["status", "updated_at"])
    return result
