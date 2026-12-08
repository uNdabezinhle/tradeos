"""Demo data for local testing — NOT for staging/production.

Creates demo@tradeos.local with cash, three shadow bots and 14 days of
synthetic hourly history (equity snapshots, round-trip trades, a few risk
rejections), so the analytics dashboard and compare screen have content.

    docker compose exec -T api python manage.py shell < scripts/demo_seed.py

Idempotent: re-running wipes and rebuilds the demo bots' history only.
"""

import random
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.utils import timezone

from billing.models import get_or_create_subscription
from bots.models import Bot, EquitySnapshot, Position, RiskRejection, Trade
from wallet.services import allocate_to_bot, ensure_cash_account, seed_cash

EMAIL = "demo@tradeos.local"
User = get_user_model()

user, created = User.objects.get_or_create(email=EMAIL, defaults={"full_name": "Demo Trader"})
if created:
    user.set_password("Demo-Trader-2026!")
    user.save()
ensure_cash_account(user)
get_or_create_subscription(user)

SPECS = [
    # name, strategy, params, drift per hour, volatility, seed
    ("BTC trend", "sma_crossover", {"fast_period": 10, "slow_period": 30}, 0.0006, 0.010, 1),
    ("ETH mean reversion", "rsi_mean_reversion", {"period": 14, "oversold": 30, "overbought": 70},
     -0.0002, 0.013, 2),
    ("BTC slow trend", "sma_crossover", {"fast_period": 20, "slow_period": 50}, 0.0003, 0.008, 3),
]

now = timezone.now().replace(minute=0, second=0, microsecond=0)
start = now - timedelta(days=14)

for name, key, params, drift, vol, seed in SPECS:
    bot = Bot.objects.filter(owner=user, name=name).first()
    if bot is None:
        bot = Bot.objects.create(
            owner=user, name=name, venue="paper",
            symbol="ETH/USDT" if "ETH" in name else "BTC/USDT", interval="1h",
            strategy_key=key, strategy_params=params, max_position_pct=D("50"),
            stop_loss_pct=D("5"), execution_mode=Bot.ExecutionMode.SHADOW,
            status=Bot.Status.PAUSED,
        )
        seed_cash(user, D("5000"), reference=f"demo-seed-{bot.id}")
        allocate_to_bot(user, bot, D("5000"))
        bot.refresh_from_db()
    EquitySnapshot.objects.filter(bot=bot).delete()
    Trade.objects.filter(bot=bot).delete()
    RiskRejection.objects.filter(bot=bot).delete()

    rng = random.Random(seed)
    price = D("60000") if "BTC" in name else D("3000")
    qty, entry, realised = D("0"), D("0"), D("0")
    snaps, trades = [], []
    for h in range(14 * 24):
        ts = start + timedelta(hours=h)
        price = (price * D(str(1 + drift + rng.gauss(0, vol)))).quantize(D("0.01"))
        # Enter/exit on a rough schedule so there are round trips to analyse
        if qty == 0 and h % 30 == 5:
            notional = bot.allocation * D("0.4")
            qty = (notional / price).quantize(D("0.00000001"))
            entry = price
            trades.append(Trade(bot=bot, symbol=bot.symbol, side="buy", quantity=qty, price=price,
                                fee=(qty * price * D("0.001")).quantize(D("0.01")),
                                client_order_id=f"demo-{bot.id.hex[:8]}-{h}-b",
                                signal_reason="Demo entry", execution_mode="shadow", executed_at=ts))
        elif qty > 0 and h % 30 == 22:
            fee = (qty * price * D("0.001")).quantize(D("0.01"))
            realised += (price - entry) * qty - fee
            trades.append(Trade(bot=bot, symbol=bot.symbol, side="sell", quantity=qty, price=price,
                                fee=fee, client_order_id=f"demo-{bot.id.hex[:8]}-{h}-s",
                                signal_reason="Demo exit", execution_mode="shadow", executed_at=ts))
            qty, entry = D("0"), D("0")
        unrealised = (price - entry) * qty if qty > 0 else D("0")
        snaps.append(EquitySnapshot(bot=bot, equity=bot.allocation + realised + unrealised,
                                    cash=bot.allocation, mark_price=price, taken_at=ts))
    EquitySnapshot.objects.bulk_create(snaps)
    Trade.objects.bulk_create(trades)
    Position.objects.update_or_create(
        bot=bot, symbol=bot.symbol,
        defaults={"quantity": qty, "average_entry": entry, "realised_pnl": realised},
    )
    for pct in ("12.4", "13.1"):
        RiskRejection.objects.create(
            bot=bot, reason=f"Position cap 50.0000% of allocation already deployed ({pct})")
    bot.last_tick_at = now
    bot.peak_equity = max(s.equity for s in snaps)
    bot.save(update_fields=["last_tick_at", "peak_equity", "updated_at"])
    print(f"{name}: {len(snaps)} snapshots, {len(trades)} trades, realised {realised:.2f}")

print(f"Demo user: {EMAIL}")
