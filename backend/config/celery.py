"""Celery application for TRADΞOS workers and beat."""

from __future__ import annotations

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("tradeos")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "dispatch-bot-ticks": {
        "task": "bots.tasks.dispatch_ticks",
        "schedule": 60.0,
    },
    "fast-risk-checks": {
        # Scalping bots: stop-loss / take-profit / max hold on the live price
        "task": "bots.tasks.fast_risk_checks",
        "schedule": 10.0,
    },
    "pool-dealings": {
        "task": "pools.tasks.process_due_dealings",
        "schedule": 3600.0,
    },
    "settle-commissions": {
        "task": "marketplace.tasks.settle_commissions",
        "schedule": 6 * 3600.0,
    },
    "expire-stale-deposits": {
        "task": "wallet.tasks.expire_stale_deposits",
        "schedule": 3600.0,
    },
    "advance-competitions": {
        "task": "competitions.tasks.advance_competitions",
        "schedule": 120.0,
    },
    "watchlist-alerts": {
        "task": "markets.tasks.run_watchlist",
        "schedule": 60.0,
    },
    "sample-zar-premium": {
        "task": "markets.tasks.sample_premium",
        "schedule": 300.0,
    },
    "prune-zar-premium": {
        "task": "markets.tasks.prune_premium",
        "schedule": 86400.0,
    },
    "reconcile-live-bots": {
        "task": "bots.tasks.reconcile_all_live",
        "schedule": 300.0,
    },
    "ledger-balance-check": {
        "task": "bots.tasks.check_ledger_balance",
        "schedule": 600.0,
    },
    "sync-venue-markets": {
        # Full market lists for Binance, Binance futures, Luno and paper
        "task": "bots.tasks.sync_markets_task",
        "schedule": 43200.0,
    },
    "billing-renewals": {
        # Renew paid plans with saved cards, lapse unpaid ones, end expired rents
        "task": "billing.tasks.billing_daily",
        "schedule": 3600.0,
    },
}
