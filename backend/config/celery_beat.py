"""Optional beat schedule — import from celery app if desired."""


CELERY_BEAT_SCHEDULE = {
    "dispatch-bot-ticks": {
        "task": "bots.tasks.dispatch_ticks",
        "schedule": 60.0,  # every 60s — filter by bot interval inside tick later
    },
}
