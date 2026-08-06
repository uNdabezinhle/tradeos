"""Pause or resume Celery beat tick dispatch (incident response)."""

from __future__ import annotations

from django.core.cache import cache
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Pause or resume global bot tick dispatch."

    def add_arguments(self, parser):
        parser.add_argument("--resume", action="store_true")
        parser.add_argument(
            "--ttl",
            type=int,
            default=0,
            help="Seconds to keep paused (0 = until --resume)",
        )

    def handle(self, *args, **options):
        if options["resume"]:
            cache.delete("global_beat_paused")
            self.stdout.write(self.style.SUCCESS("Beat dispatch resumed"))
            return
        ttl = options["ttl"] or None
        cache.set("global_beat_paused", "1", timeout=ttl)
        self.stdout.write(
            self.style.WARNING(
                f"Beat dispatch PAUSED{f' for {ttl}s' if ttl else ' until --resume'}"
            )
        )
