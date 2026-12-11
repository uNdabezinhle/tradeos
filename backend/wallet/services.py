"""Ledger posting and capital allocation. Money paths use Decimal only."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from wallet.models import Account, LedgerEntry, LedgerTransaction


class LedgerError(Exception):
    pass


def ensure_cash_account(user, asset: str = "USDT") -> Account:
    account, _ = Account.objects.get_or_create(
        owner=user,
        type=Account.Type.USER_CASH,
        asset=asset,
        label="Main",
    )
    return account


def ensure_bot_account(user, bot_id, asset: str = "USDT") -> Account:
    account, _ = Account.objects.get_or_create(
        owner=user,
        type=Account.Type.BOT_ALLOCATION,
        asset=asset,
        label=str(bot_id),
    )
    return account


def get_external_account(asset: str = "USDT") -> Account:
    account, _ = Account.objects.get_or_create(
        owner=None,
        type=Account.Type.EXTERNAL,
        asset=asset,
        label="system",
    )
    return account


def account_balance(account: Account) -> Decimal:
    total = LedgerEntry.objects.filter(account=account).aggregate(s=Sum("amount"))["s"]
    return total if total is not None else Decimal("0")


@transaction.atomic
def post(
    *,
    kind: str,
    reference: str,
    legs: Iterable[tuple[Account, Decimal]],
    memo: str = "",
    asset: str = "USDT",
) -> LedgerTransaction:
    """
    Post a balanced double-entry transaction.

    Legs must sum to zero (FR-010). Idempotent on `reference` (FR-015):
    repeating the same reference returns the original transaction.
    """
    existing = LedgerTransaction.objects.filter(reference=reference).first()
    if existing is not None:
        return existing

    legs_list = list(legs)
    if not legs_list:
        raise LedgerError("Transaction requires at least one leg")

    for account, amount in legs_list:
        if not isinstance(amount, Decimal):
            raise LedgerError("All amounts must be Decimal")
        if account.asset != asset:
            raise LedgerError("Asset mismatch on account")

    total = sum((amount for _, amount in legs_list), Decimal("0"))
    if total != Decimal("0"):
        raise LedgerError(f"Legs must sum to zero, got {total}")

    tx = LedgerTransaction.objects.create(kind=kind, reference=reference, memo=memo)
    for account, amount in legs_list:
        LedgerEntry.objects.create(
            transaction=tx, account=account, amount=amount, asset=asset
        )
    return tx


@transaction.atomic
def seed_cash(user, amount: Decimal, reference: str, asset: str = "USDT") -> LedgerTransaction:
    """Credit user cash from external (demo/seed only — not real custody)."""
    if amount <= 0:
        raise LedgerError("Seed amount must be positive")
    cash = ensure_cash_account(user, asset)
    external = get_external_account(asset)
    return post(
        kind=LedgerTransaction.Kind.SEED,
        reference=reference,
        legs=[(cash, amount), (external, -amount)],
        memo="Seed cash",
        asset=asset,
    )


@transaction.atomic
def allocate_to_bot(
    user, bot, amount: Decimal, asset: str = "USDT"
) -> LedgerTransaction:
    """Move capital from user cash to bot allocation (FR-013/014)."""
    if amount <= 0:
        raise LedgerError("Allocation must be positive")
    if hasattr(bot, "competition_entry"):
        raise LedgerError("Competition bots trade a fixed contest balance, not wallet money.")
    if hasattr(bot, "pool"):
        raise LedgerError("Pool bots are funded by members' contributions, not allocations")
    cash = ensure_cash_account(user, asset)
    available = account_balance(cash)
    if amount > available:
        raise LedgerError("Insufficient available balance")
    bot_acct = ensure_bot_account(user, bot.id, asset)
    reference = f"alloc:{bot.id}:{amount}:{bot.allocation}"
    # Use a caller-stable reference when possible; include amount for uniqueness of sequential allocs.
    import uuid

    reference = f"alloc:{bot.id}:{uuid.uuid4()}"
    tx = post(
        kind=LedgerTransaction.Kind.ALLOCATION,
        reference=reference,
        legs=[(cash, -amount), (bot_acct, amount)],
        memo=f"Allocate to bot {bot.id}",
        asset=asset,
    )
    bot.allocation = (bot.allocation or Decimal("0")) + amount
    bot.save(update_fields=["allocation"])
    return tx


@transaction.atomic
def deallocate_from_bot(
    user, bot, amount: Decimal, asset: str = "USDT"
) -> LedgerTransaction:
    """Return capital from a stopped bot with no open position (FR-017)."""
    if amount <= 0:
        raise LedgerError("Deallocation must be positive")
    if hasattr(bot, "competition_entry"):
        raise LedgerError("Competition bots trade a fixed contest balance, not wallet money.")
    if hasattr(bot, "pool"):
        raise LedgerError("Pool money leaves through member withdrawals at dealing")
    status = getattr(bot, "status", None)
    if status == "running":
        raise LedgerError("Stop or pause the bot before withdrawing capital")
    # No open position required
    from bots.models import Position

    pos = Position.objects.filter(bot=bot).first()
    if pos is not None and pos.quantity > 0:
        raise LedgerError("Close the position (liquidate) before withdrawing capital")
    bot_acct = ensure_bot_account(user, bot.id, asset)
    bot_bal = account_balance(bot_acct)
    if amount > bot_bal:
        raise LedgerError("Deallocation exceeds bot allocation")
    cash = ensure_cash_account(user, asset)
    import uuid

    reference = f"dealloc:{bot.id}:{uuid.uuid4()}"
    tx = post(
        kind=LedgerTransaction.Kind.DEALLOCATION,
        reference=reference,
        legs=[(bot_acct, -amount), (cash, amount)],
        memo=f"Deallocate from bot {bot.id}",
        asset=asset,
    )
    bot.allocation = max(Decimal("0"), (bot.allocation or Decimal("0")) - amount)
    bot.save(update_fields=["allocation"])
    return tx
