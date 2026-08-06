"""
Pre-production readiness check.

  python manage.py check_prod_ready
  python manage.py check_prod_ready --strict  # exit 1 on any failure
"""

from __future__ import annotations

import os

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Validate production configuration and legal gates."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true")

    def handle(self, *args, **options):
        checks = []

        def ok(name, passed, detail=""):
            checks.append((name, passed, detail))

        ok(
            "SECRET_KEY not default",
            not str(settings.SECRET_KEY).startswith("dev-only")
            and "change-me" not in str(settings.SECRET_KEY).lower(),
        )
        ok("DEBUG is False", settings.DEBUG is False)
        ok(
            "CREDENTIAL_KEY set",
            bool(getattr(settings, "CREDENTIAL_KEY", "")),
        )
        ok(
            "DATABASE_URL or postgres",
            "postgresql" in settings.DATABASES["default"]["ENGINE"]
            or bool(os.environ.get("DATABASE_URL")),
            settings.DATABASES["default"]["ENGINE"],
        )
        live = getattr(settings, "LIVE_TRADING_ENABLED", False)
        legal = getattr(settings, "LEGAL_LIVE_APPROVED", False)
        ok(
            "Live flags consistent",
            not live or legal,
            f"LIVE={live} LEGAL={legal}",
        )
        billing = getattr(settings, "BILLING_ENABLED", False)
        if billing:
            ok(
                "Paystack or Stripe secret when billing on",
                bool(settings.PAYSTACK_SECRET_KEY or settings.STRIPE_SECRET_KEY),
            )
            if settings.PAYSTACK_SECRET_KEY.startswith("sk_test_"):
                ok(
                    "WARN: production BILLING_ENABLED with test Paystack key",
                    False,
                    "use sk_live_ only after legal + intentional go-live",
                )
        else:
            ok("Billing disabled (or secrets optional)", True)

        sandbox = getattr(settings, "PAYSTACK_SANDBOX", False)
        if sandbox and billing:
            ok(
                "Do not combine PAYSTACK_SANDBOX with BILLING_ENABLED in prod",
                False,
                "sandbox is for test keys only",
            )

        failed = 0
        for name, passed, detail in checks:
            mark = "OK" if passed else "FAIL"
            style = self.style.SUCCESS if passed else self.style.ERROR
            self.stdout.write(style(f"[{mark}] {name}" + (f" — {detail}" if detail else "")))
            if not passed:
                failed += 1

        self.stdout.write("")
        self.stdout.write(
            "Reminders: counsel FAIS memo, POPIA Information Officer, "
            "finalise legal/*.md, kill-switch drill, CREDENTIAL_KEY offline backup."
        )
        if options["strict"] and failed:
            raise SystemExit(1)
