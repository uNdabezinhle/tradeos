"""
Re-encrypt all VenueCredential rows with a new Fernet key.

Usage:
  set CREDENTIAL_KEY_OLD=<old>
  set CREDENTIAL_KEY_NEW=<new>
  python manage.py rotate_credential_key
  # then set CREDENTIAL_KEY to the new key and restart
"""

from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken
from django.core.management.base import BaseCommand, CommandError

from accounts.models import VenueCredential


class Command(BaseCommand):
    help = "Re-encrypt venue credentials with a new CREDENTIAL_KEY."

    def handle(self, *args, **options):
        old_k = os.environ.get("CREDENTIAL_KEY_OLD", "").encode()
        new_k = os.environ.get("CREDENTIAL_KEY_NEW", "").encode()
        if not old_k or not new_k:
            raise CommandError("Set CREDENTIAL_KEY_OLD and CREDENTIAL_KEY_NEW env vars")
        old_f = Fernet(old_k)
        new_f = Fernet(new_k)
        ok = 0
        fail = 0
        for cred in VenueCredential.objects.all().iterator():
            try:
                plain = old_f.decrypt(bytes(cred.ciphertext))
                cred.ciphertext = new_f.encrypt(plain)
                cred.save(update_fields=["ciphertext"])
                ok += 1
            except InvalidToken:
                fail += 1
                self.stderr.write(f"Failed credential {cred.id}")
        self.stdout.write(self.style.SUCCESS(f"Re-encrypted {ok}; failed {fail}"))
        self.stdout.write("Update CREDENTIAL_KEY to the new key and restart all processes.")
