"""Turn model changes into notifications, so trading code needs no hooks."""

from __future__ import annotations

from decimal import Decimal

from django.db.models.signals import post_init, post_save
from django.dispatch import receiver

from bots.models import Bot, Trade
from marketplace.models import CommissionCharge
from notifications.models import Kind
from notifications.services import notify
from wallet.models import Deposit, Withdrawal

RISK_PREFIXES = ("Stop-loss", "Take-profit", "Liquidation guard", "Time exit",
                 "Trailing stop", "Break-even stop",
                 "Exchange stop", "Account risk guard")


def _num(v, places: str = "0.01") -> str:
    try:
        return f"{Decimal(v).quantize(Decimal(places)).normalize():f}"
    except Exception:
        return str(v)


def _track(sender, instance, fields):
    # __dict__ only: reading a deferred field (.only()/.defer()) would query the DB.
    instance._notif_orig = {f: instance.__dict__[f] for f in fields if f in instance.__dict__}


@receiver(post_init, sender=Bot)
def _bot_init(sender, instance, **kwargs):
    _track(sender, instance, ("status", "execution_mode"))


@receiver(post_init, sender=Withdrawal)
def _wd_init(sender, instance, **kwargs):
    _track(sender, instance, ("status",))


@receiver(post_init, sender=Deposit)
def _dep_init(sender, instance, **kwargs):
    _track(sender, instance, ("status",))


@receiver(post_init, sender=CommissionCharge)
def _charge_init(sender, instance, **kwargs):
    _track(sender, instance, ("status",))


def _changed(instance, field) -> bool:
    orig = getattr(instance, "_notif_orig", {})
    return field in orig and orig[field] != getattr(instance, field)


def _after_save(instance):
    _track(type(instance), instance, tuple(getattr(instance, "_notif_orig", {}).keys()))


@receiver(post_save, sender=Trade)
def _trade_saved(sender, instance: Trade, created, **kwargs):
    if not created:
        return
    bot = instance.bot
    reason = instance.signal_reason or ""
    if bot.source_listing_id:
        from marketplace.services import redact_reason, strategy_hidden

        if strategy_hidden(bot):
            reason = redact_reason(reason)
    risk = reason.startswith(RISK_PREFIXES)
    mode = "LIVE" if instance.execution_mode == "live" else "demo"
    notify(
        bot.owner, Kind.RISK_EXIT if risk else Kind.FILL,
        f"{bot.name}: {instance.side.upper()} {_num(instance.quantity, '0.00000001')} "
        f"{instance.symbol} @ {_num(instance.price, '0.00000001')}",
        f"{reason} ({mode})",
        data={"bot_id": str(bot.id), "trade_id": str(instance.id)},
    )


@receiver(post_save, sender=Bot)
def _bot_saved(sender, instance: Bot, created, **kwargs):
    if created:
        _after_save(instance)
        return
    if _changed(instance, "status") and instance.status == Bot.Status.ERROR:
        notify(instance.owner, Kind.BOT_ERROR, f"{instance.name} stopped",
               instance.last_error or "The bot hit an error and stopped.",
               data={"bot_id": str(instance.id)}, dedupe_key=f"bot_error:{instance.id}")
    if (_changed(instance, "execution_mode")
            and instance.execution_mode == Bot.ExecutionMode.SHADOW and instance.demoted_at):
        notify(instance.owner, Kind.DEMOTION, f"{instance.name} moved back to demo",
               instance.demotion_reason or "", data={"bot_id": str(instance.id)})
    _after_save(instance)


@receiver(post_save, sender=CommissionCharge)
def _charge_saved(sender, instance: CommissionCharge, created, **kwargs):
    title = instance.listing.title
    if created:
        notify(instance.creator, Kind.PAYOUT, f"Commission earned: {title}",
               f"{_num(instance.creator_amount)} USDT accrued from a copier's live profit.",
               data={"charge_id": str(instance.id)})
    elif _changed(instance, "status") and instance.status == CommissionCharge.Status.SETTLED:
        notify(instance.creator, Kind.PAYOUT, f"Commission paid: {title}",
               f"{_num(instance.creator_amount)} USDT added to your wallet.",
               data={"charge_id": str(instance.id)})
        notify(instance.subscriber, Kind.PAYOUT, f"Commission paid: {title}",
               f"{_num(instance.commission)} USDT paid from your wallet.",
               data={"charge_id": str(instance.id)})
    _after_save(instance)


@receiver(post_save, sender=Deposit)
def _deposit_saved(sender, instance: Deposit, created, **kwargs):
    if not created and _changed(instance, "status"):
        if instance.status == Deposit.Status.CREDITED:
            notify(instance.user, Kind.WALLET, "Top-up received",
                   f"R{instance.amount_zar} → {_num(instance.amount_usdt)} USDT credited.",
                   data={"deposit_id": str(instance.id)})
        elif instance.status == Deposit.Status.FAILED:
            notify(instance.user, Kind.WALLET, "Top-up needs attention", instance.failure,
                   data={"deposit_id": str(instance.id)})
    _after_save(instance)


@receiver(post_save, sender=Withdrawal)
def _withdrawal_saved(sender, instance: Withdrawal, created, **kwargs):
    if not created and _changed(instance, "status"):
        labels = {
            Withdrawal.Status.PAID: ("Withdrawal paid",
                                     f"R{instance.amount_zar} sent to ••"
                                     f"{instance.payout_method.account_last4}."),
            Withdrawal.Status.FAILED: ("Withdrawal failed", instance.note),
            Withdrawal.Status.REJECTED: ("Withdrawal rejected", instance.note),
        }
        if instance.status in labels:
            t, b = labels[instance.status]
            notify(instance.user, Kind.WALLET, t, b, data={"withdrawal_id": str(instance.id)})
    _after_save(instance)
