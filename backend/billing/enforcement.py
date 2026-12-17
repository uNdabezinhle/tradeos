"""Server-side tier limits (FR-080). On downgrade, pause excess bots (FR-083)."""

from __future__ import annotations

from billing.models import effective_tier_key, get_or_create_subscription
from billing.tiers import get_tier
from bots.models import Bot


class TierLimitError(Exception):
    def __init__(self, message: str, code: str = "tier_limit"):
        super().__init__(message)
        self.code = code


def user_tier(user):
    get_or_create_subscription(user)
    return get_tier(effective_tier_key(user))


def _extra_slots(user) -> int:
    from billing.payments import extra_bot_slots

    return extra_bot_slots(user)


def assert_can_create_bot(user, *, execution_mode: str, venue: str,
                          interval: str | None = None) -> None:
    tier = user_tier(user)
    mode = (execution_mode or "shadow").lower()
    extra = _extra_slots(user)
    if interval:
        from billing.payments import PaymentRequired, assert_interval_allowed

        try:
            assert_interval_allowed(user, interval)
        except PaymentRequired as exc:
            raise TierLimitError(str(exc), code=exc.code) from exc

    if mode == "live":
        if tier.live_bots == 0:
            raise TierLimitError(
                f"Tier '{tier.display_name}' does not include live bots. Upgrade to Trader or higher.",
                code="live_not_in_tier",
            )
        if tier.live_bots is not None:
            n = Bot.objects.filter(
                owner=user, execution_mode=Bot.ExecutionMode.LIVE
            ).exclude(status=Bot.Status.STOPPED).count()
            if n >= tier.live_bots + extra:
                raise TierLimitError(
                    f"Live bot limit reached ({tier.live_bots + extra}). Upgrade, add a bot "
                    "slot, or stop a live bot.",
                    code="live_bot_limit",
                )
    else:
        if tier.shadow_bots is not None:
            n = (
                Bot.objects.filter(owner=user)
                .exclude(status=Bot.Status.STOPPED)
                .exclude(execution_mode=Bot.ExecutionMode.LIVE)
                .count()
            )
            if n >= tier.shadow_bots + extra:
                raise TierLimitError(
                    f"Shadow bot limit reached ({tier.shadow_bots + extra}). Upgrade, add a "
                    "bot slot, or stop a bot.",
                    code="shadow_bot_limit",
                )

    if tier.venues is not None:
        v = (venue or "paper").lower()
        if v not in tier.venues:
            raise TierLimitError(
                f"Venue '{venue}' is not available on the {tier.display_name} tier.",
                code="venue_not_in_tier",
            )


def assert_can_start_bot(user, bot) -> None:
    tier = user_tier(user)
    if bot.execution_mode == Bot.ExecutionMode.LIVE:
        if tier.live_bots == 0:
            raise TierLimitError(
                "Live trading is not included in your tier.",
                code="live_not_in_tier",
            )
        running_live = Bot.objects.filter(
            owner=user,
            execution_mode=Bot.ExecutionMode.LIVE,
            status=Bot.Status.RUNNING,
        ).count()
        if tier.live_bots is not None and running_live >= tier.live_bots + _extra_slots(user):
            if bot.status != Bot.Status.RUNNING:
                raise TierLimitError(
                    f"Live running bot limit ({tier.live_bots}) reached.",
                    code="live_bot_limit",
                )


def pause_excess_bots_for_tier(user, tier_key: str) -> int:
    """
    On downgrade/lapse: pause (not delete) bots exceeding new limits (FR-083).
    """
    tier = get_tier(tier_key)
    paused = 0

    # Live bots beyond limit
    live_qs = Bot.objects.filter(
        owner=user,
        execution_mode=Bot.ExecutionMode.LIVE,
        status=Bot.Status.RUNNING,
    ).order_by("created_at")
    if tier.live_bots is not None:
        excess = list(live_qs[tier.live_bots :])
        for b in excess:
            b.status = Bot.Status.PAUSED
            b.last_error = "Paused: exceeds tier live-bot limit after plan change"
            b.save(update_fields=["status", "last_error", "updated_at"])
            paused += 1
    if tier.live_bots == 0:
        for b in Bot.objects.filter(
            owner=user,
            execution_mode=Bot.ExecutionMode.LIVE,
            status=Bot.Status.RUNNING,
        ):
            b.status = Bot.Status.PAUSED
            b.last_error = "Paused: live trading not included in current tier"
            b.save(update_fields=["status", "last_error", "updated_at"])
            paused += 1

    # Shadow bots beyond limit
    if tier.shadow_bots is not None:
        shadow_running = Bot.objects.filter(owner=user, status=Bot.Status.RUNNING).exclude(
            execution_mode=Bot.ExecutionMode.LIVE
        ).order_by("created_at")
        for b in list(shadow_running[tier.shadow_bots :]):
            b.status = Bot.Status.PAUSED
            b.last_error = "Paused: exceeds tier shadow-bot limit after plan change"
            b.save(update_fields=["status", "last_error", "updated_at"])
            paused += 1

    return paused
