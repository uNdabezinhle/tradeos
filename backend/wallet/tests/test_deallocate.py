"""Deallocate capital from stopped bot with no position."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model

from bots.models import Bot, Position
from wallet.services import (
    LedgerError,
    account_balance,
    allocate_to_bot,
    deallocate_from_bot,
    ensure_cash_account,
    seed_cash,
)

User = get_user_model()


@pytest.mark.django_db
def test_deallocate_after_stop():
    user = User.objects.create_user(email="da@example.co.za", password="SecurePass1234!")
    seed_cash(user, Decimal("5000"), reference="seed-da")
    bot = Bot.objects.create(
        owner=user,
        name="DA bot",
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        status=Bot.Status.STOPPED,
        execution_mode=Bot.ExecutionMode.SHADOW,
    )
    allocate_to_bot(user, bot, Decimal("1000"))
    bot.refresh_from_db()
    assert bot.allocation == Decimal("1000")

    deallocate_from_bot(user, bot, Decimal("400"))
    bot.refresh_from_db()
    assert bot.allocation == Decimal("600")
    # 5000 seed - 1000 alloc + 400 dealloc = 4400
    assert account_balance(ensure_cash_account(user)) == Decimal("4400")


@pytest.mark.django_db
def test_deallocate_blocked_with_position():
    user = User.objects.create_user(email="da2@example.co.za", password="SecurePass1234!")
    seed_cash(user, Decimal("5000"), reference="seed-da2")
    bot = Bot.objects.create(
        owner=user,
        name="DA2",
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        status=Bot.Status.PAUSED,
        execution_mode=Bot.ExecutionMode.SHADOW,
        symbol="BTC/USDT",
    )
    allocate_to_bot(user, bot, Decimal("1000"))
    Position.objects.create(
        bot=bot, symbol="BTC/USDT", quantity=Decimal("0.01"), average_entry=Decimal("50000")
    )
    with pytest.raises(LedgerError, match="position"):
        deallocate_from_bot(user, bot, Decimal("100"))
