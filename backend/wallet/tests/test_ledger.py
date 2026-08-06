"""Ledger invariants — unbalanced legs rejected; property test balance integrity."""

from __future__ import annotations

import random
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model

from wallet.models import Account, LedgerEntry, LedgerTransaction
from wallet.services import LedgerError, account_balance, ensure_cash_account, post, seed_cash

User = get_user_model()


@pytest.fixture
def user(db):
    return User.objects.create_user(email="trader@example.co.za", password="SecurePass123!")


@pytest.mark.django_db
class TestLedgerPost:
    def test_rejects_unbalanced_legs(self, user):
        cash = ensure_cash_account(user)
        external, _ = Account.objects.get_or_create(
            owner=None,
            type=Account.Type.EXTERNAL,
            asset="USDT",
            label="system",
        )
        with pytest.raises(LedgerError, match="sum to zero"):
            post(
                kind=LedgerTransaction.Kind.SEED,
                reference="bad-1",
                legs=[(cash, Decimal("100")), (external, Decimal("-50"))],
            )

    def test_idempotent_on_reference(self, user):
        tx1 = seed_cash(user, Decimal("1000"), reference="seed-idem-1")
        tx2 = seed_cash(user, Decimal("1000"), reference="seed-idem-1")
        assert tx1.id == tx2.id
        assert account_balance(ensure_cash_account(user)) == Decimal("1000")
        assert LedgerTransaction.objects.filter(reference="seed-idem-1").count() == 1

    def test_amounts_must_be_decimal(self, user):
        cash = ensure_cash_account(user)
        external, _ = Account.objects.get_or_create(
            owner=None,
            type=Account.Type.EXTERNAL,
            asset="USDT",
            label="system",
        )
        with pytest.raises(LedgerError, match="Decimal"):
            post(
                kind=LedgerTransaction.Kind.SEED,
                reference="float-bad",
                legs=[(cash, 100.0), (external, -100.0)],  # type: ignore[list-item]
            )


@pytest.mark.django_db
def test_property_randomised_transactions_leave_ledger_balanced(user):
    """1,000 randomised transactions — every account balance equals sum of entries."""
    rng = random.Random(42)
    cash = ensure_cash_account(user)
    external, _ = Account.objects.get_or_create(
        owner=None,
        type=Account.Type.EXTERNAL,
        asset="USDT",
        label="system",
    )
    bot_acct, _ = Account.objects.get_or_create(
        owner=user,
        type=Account.Type.BOT_ALLOCATION,
        asset="USDT",
        label="bot-prop",
    )

    # Seed
    seed_cash(user, Decimal("100000"), reference="prop-seed")

    for i in range(1000):
        # Random small allocation / deallocation style balanced moves between cash and bot
        amount = Decimal(rng.randint(1, 50))
        # Only allocate if cash can cover
        if account_balance(cash) >= amount and rng.random() < 0.6:
            post(
                kind=LedgerTransaction.Kind.ALLOCATION,
                reference=f"prop-alloc-{i}",
                legs=[(cash, -amount), (bot_acct, amount)],
            )
        elif account_balance(bot_acct) >= amount:
            post(
                kind=LedgerTransaction.Kind.DEALLOCATION,
                reference=f"prop-dealloc-{i}",
                legs=[(bot_acct, -amount), (cash, amount)],
            )
        else:
            # balanced no-op style external wash that nets zero on cash
            post(
                kind=LedgerTransaction.Kind.ADJUSTMENT,
                reference=f"prop-adj-{i}",
                legs=[(cash, amount), (external, -amount)],
            )
            post(
                kind=LedgerTransaction.Kind.ADJUSTMENT,
                reference=f"prop-adj-back-{i}",
                legs=[(cash, -amount), (external, amount)],
            )

    for acct in (cash, bot_acct, external):
        derived = account_balance(acct)
        summed = LedgerEntry.objects.filter(account=acct).values_list("amount", flat=True)
        total = sum(summed, Decimal("0"))
        assert derived == total

    # Global double-entry: all entry amounts sum to zero
    grand = sum(LedgerEntry.objects.values_list("amount", flat=True), Decimal("0"))
    assert grand == Decimal("0")
