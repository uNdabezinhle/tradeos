"""Full tick path + liquidation integration tests."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots.engine import liquidate_bot_sync, run_tick_sync
from bots.models import Bot, Position, Trade
from wallet.services import allocate_to_bot, seed_cash

User = get_user_model()


@pytest.fixture
def user_bot(db):
    user = User.objects.create_user(
        email="engine@example.co.za", password="SecurePass1234!"
    )
    seed_cash(user, Decimal("10000"), reference="seed-engine")
    bot = Bot.objects.create(
        owner=user,
        name="Engine bot",
        venue="paper",
        symbol="BTC/USDT",
        interval="1h",
        strategy_key="sma_crossover",
        strategy_params={"fast_period": 5, "slow_period": 20},
        allocation=Decimal("0"),
        max_position_pct=Decimal("50"),
        stop_loss_pct=Decimal("50"),  # loose so tests can open
        max_drawdown_pct=Decimal("90"),
        execution_mode=Bot.ExecutionMode.SHADOW,
        status=Bot.Status.RUNNING,
    )
    allocate_to_bot(user, bot, Decimal("5000"))
    bot.refresh_from_db()
    return user, bot


@pytest.mark.django_db
def test_tick_writes_equity_snapshot(user_bot):
    _, bot = user_bot
    result = run_tick_sync(bot.id)
    assert result["ok"] is True
    bot.refresh_from_db()
    assert bot.last_tick_at is not None
    assert bot.equity_snapshots.exists()


@pytest.mark.django_db
def test_liquidate_closes_position(user_bot):
    _, bot = user_bot
    Position.objects.update_or_create(
        bot=bot,
        symbol=bot.symbol,
        defaults={
            "quantity": Decimal("0.1"),
            "average_entry": Decimal("50000"),
            "realised_pnl": Decimal("0"),
        },
    )
    result = liquidate_bot_sync(bot.id)
    assert result["ok"] is True
    bot.refresh_from_db()
    assert bot.status == Bot.Status.STOPPED
    pos = Position.objects.get(bot=bot, symbol=bot.symbol)
    assert pos.quantity == Decimal("0")
    assert Trade.objects.filter(bot=bot, side="sell").exists()


@pytest.mark.django_db
def test_e2e_register_seed_allocate_start(settings):
    settings.DEBUG = True
    settings.CELERY_TASK_ALWAYS_EAGER = True
    client = APIClient()
    reg = client.post(
        "/api/v1/auth/register/",
        {
            "email": "e2e@example.co.za",
            "password": "SecurePass1234!",
            "country": "ZA",
        },
        format="json",
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/v1/auth/login/",
        {"email": "e2e@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")

    seed = client.post("/api/v1/wallet/seed/", {"amount": "10000"}, format="json")
    assert seed.status_code == 200

    create = client.post(
        "/api/v1/bots/",
        {
            "name": "E2E shadow",
            "venue": "paper",
            "symbol": "BTC/USDT",
            "interval": "1h",
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "execution_mode": "shadow",
            "max_position_pct": "25",
        },
        format="json",
    )
    assert create.status_code == 201, create.data
    bot_id = create.data["id"]

    alloc = client.post(
        "/api/v1/wallet/allocate/",
        {"bot_id": bot_id, "amount": "2000"},
        format="json",
    )
    assert alloc.status_code == 200, alloc.data
    assert Decimal(alloc.data["allocation"]) == Decimal("2000")

    start = client.post(f"/api/v1/bots/{bot_id}/start/")
    assert start.status_code == 200
    assert start.data["status"] == "running"

    equity = client.get(f"/api/v1/bots/{bot_id}/equity/")
    assert equity.status_code == 200
