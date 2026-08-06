"""Live engine path with mocked adapter (no real venue network)."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from django.contrib.auth import get_user_model

from accounts.crypto import encrypt_credentials, key_hint
from accounts.models import VenueCredential
from bots.engine import run_tick_sync
from bots.models import Bot, EquitySnapshot
from brokers.base import Candle, OrderResult, OrderSide, Quote
from wallet.services import allocate_to_bot, seed_cash

User = get_user_model()


@pytest.mark.django_db
def test_live_tick_with_mock_adapter(settings):
    settings.DEBUG = True
    settings.LIVE_TRADING_ENABLED = True
    settings.LEGAL_LIVE_APPROVED = True

    user = User.objects.create_user(
        email="livemock@example.co.za",
        password="SecurePass1234!",
        totp_enabled=True,
        live_trading_enabled=True,
    )
    from billing.models import get_or_create_subscription

    sub = get_or_create_subscription(user)
    sub.tier = "pro"
    sub.save()

    VenueCredential.objects.create(
        user=user,
        venue="binance",
        label="main",
        ciphertext=encrypt_credentials("testkey12", "testsecret"),
        key_hint=key_hint("testkey12"),
        is_read_only=False,
    )
    seed_cash(user, Decimal("10000"), reference="live-mock-seed")
    bot = Bot.objects.create(
        owner=user,
        name="Live mock",
        venue="binance",
        symbol="BTC/USDT",
        interval="1h",
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        execution_mode=Bot.ExecutionMode.LIVE,
        status=Bot.Status.RUNNING,
        max_position_pct=Decimal("50"),
        stop_loss_pct=Decimal("50"),
        max_drawdown_pct=Decimal("90"),
    )
    allocate_to_bot(user, bot, Decimal("5000"))
    bot.refresh_from_db()

    mid = Decimal("50000")
    candles = [
        Candle(mid, mid, mid, mid, Decimal("1"), 1_700_000_000 + i * 3600)
        for i in range(30)
    ]
    quote = Quote(
        symbol="BTC/USDT",
        bid=mid - Decimal("5"),
        ask=mid + Decimal("5"),
        ts=candles[-1].ts,
    )
    mock_adapter = MagicMock()
    mock_adapter.get_candles = AsyncMock(return_value=candles)
    mock_adapter.get_quote = AsyncMock(return_value=quote)
    mock_adapter.place_order = AsyncMock(
        return_value=OrderResult(
            client_order_id="x",
            venue_order_id="v1",
            symbol="BTC/USDT",
            side=OrderSide.BUY,
            quantity=Decimal("0.01"),
            price=mid + Decimal("5"),
            fee=Decimal("1"),
            fee_asset="USDT",
            status="filled",
        )
    )

    with patch("bots.engine._build_adapter_for_bot", return_value=mock_adapter):
        result = run_tick_sync(bot.id)

    assert result["ok"] is True
    bot.refresh_from_db()
    assert bot.last_tick_at is not None
    assert EquitySnapshot.objects.filter(bot=bot).exists()
