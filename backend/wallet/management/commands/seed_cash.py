"""
Seed demo cash into a user's ledger (not real money — bookkeeping only).

Usage:
  python manage.py seed_cash trader@example.co.za --amount 10000
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from wallet.services import account_balance, ensure_cash_account, seed_cash

User = get_user_model()


class Command(BaseCommand):
    help = "Credit USDT cash to a user via balanced ledger entry (demo/shadow only)."

    def add_arguments(self, parser):
        parser.add_argument("email", type=str)
        parser.add_argument("--amount", type=str, default="10000")
        parser.add_argument(
            "--reference",
            type=str,
            default="",
            help="Idempotency key; defaults to seed:<email>:<amount>",
        )

    def handle(self, *args, **options):
        email = options["email"].lower()
        amount = Decimal(options["amount"])
        if amount <= 0:
            raise CommandError("amount must be positive")
        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist as exc:
            raise CommandError(f"No user with email {email}") from exc

        reference = options["reference"] or f"seed:{email}:{amount}"
        seed_cash(user, amount, reference=reference)
        bal = account_balance(ensure_cash_account(user))
        self.stdout.write(self.style.SUCCESS(f"Seeded {amount} USDT. Cash balance={bal}"))
