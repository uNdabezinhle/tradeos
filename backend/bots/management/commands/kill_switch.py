"""
Emergency kill switch — pause beat targets by stopping running bots.

Usage:
  python manage.py kill_switch                  # stop ALL running bots
  python manage.py kill_switch --email user@x   # one user
  python manage.py kill_switch --live-only      # only LIVE execution mode
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from bots.models import Bot

User = get_user_model()


class Command(BaseCommand):
    help = "Stop running bots immediately (incident kill switch)."

    def add_arguments(self, parser):
        parser.add_argument("--email", type=str, default="")
        parser.add_argument(
            "--live-only",
            action="store_true",
            help="Only stop bots in live execution mode",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would stop without changing status",
        )

    def handle(self, *args, **options):
        qs = Bot.objects.filter(status=Bot.Status.RUNNING)
        if options["email"]:
            try:
                user = User.objects.get(email__iexact=options["email"])
            except User.DoesNotExist:
                self.stderr.write(self.style.ERROR("User not found"))
                return
            qs = qs.filter(owner=user)
        if options["live_only"]:
            qs = qs.filter(execution_mode=Bot.ExecutionMode.LIVE)

        count = qs.count()
        if options["dry_run"]:
            self.stdout.write(f"Would stop {count} bot(s)")
            for b in qs[:50]:
                self.stdout.write(f"  {b.id} {b.name} {b.execution_mode}")
            return

        updated = qs.update(status=Bot.Status.STOPPED)
        self.stdout.write(
            self.style.WARNING(
                f"Kill switch: stopped {updated} bot(s). "
                "Also pause Celery beat if orders may still be in flight."
            )
        )
