#!/usr/bin/env python3
"""
Lightweight load check for tick dispatch (not full venue load).

  cd backend
  set CELERY_TASK_ALWAYS_EAGER=True
  python ../scripts/load_test_ticks.py --bots 50
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("CELERY_TASK_ALWAYS_EAGER", "True")

import django

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402

from bots.engine import run_tick_sync  # noqa: E402
from bots.models import Bot  # noqa: E402
from wallet.services import allocate_to_bot, seed_cash  # noqa: E402

User = get_user_model()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--bots", type=int, default=20)
    args = p.parse_args()

    user, _ = User.objects.get_or_create(
        email="load@example.co.za",
        defaults={"is_active": True},
    )
    if not user.has_usable_password():
        user.set_password("SecurePass1234!")
        user.save()
    seed_cash(user, Decimal("1000000"), reference="load-seed")

    bots = []
    for i in range(args.bots):
        bot = Bot.objects.create(
            owner=user,
            name=f"load-{i}",
            venue="paper",
            symbol="BTC/USDT",
            interval="1h",
            strategy_key="sma_crossover",
            strategy_params={"fast_period": 5, "slow_period": 20},
            status=Bot.Status.RUNNING,
            execution_mode=Bot.ExecutionMode.SHADOW,
            max_position_pct=Decimal("25"),
        )
        allocate_to_bot(user, bot, Decimal("1000"))
        bots.append(bot)

    t0 = time.perf_counter()
    ok = 0
    for b in bots:
        r = run_tick_sync(b.id)
        if r.get("ok"):
            ok += 1
    elapsed = time.perf_counter() - t0
    print(f"bots={args.bots} ok={ok} elapsed_s={elapsed:.2f} ticks_per_s={args.bots/elapsed:.1f}")
    return 0 if ok == args.bots else 1


if __name__ == "__main__":
    raise SystemExit(main())
