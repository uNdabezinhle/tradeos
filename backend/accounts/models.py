"""User identity, TOTP, venue credentials, control audit log."""

from __future__ import annotations

import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models


class UserManager(BaseUserManager):
    def create_user(self, email: str, password: str | None = None, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=255, blank=True)
    country = models.CharField(max_length=2, default="ZA")
    totp_secret = models.CharField(max_length=64, blank=True, default="")
    totp_enabled = models.BooleanField(default=False)
    # Hashed recovery codes (one-time), JSON list of sha256 hex digests
    totp_recovery_hashes = models.JSONField(default=list, blank=True)
    live_trading_enabled = models.BooleanField(default=False)
    # Keycloak subject (token "sub") once the account is linked to Keycloak
    keycloak_sub = models.CharField(max_length=64, unique=True, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    deletion_requested_at = models.DateTimeField(null=True, blank=True)
    date_joined = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "accounts_user"

    def __str__(self) -> str:
        return self.email

    @property
    def auth_provider(self) -> str:
        return "keycloak" if self.keycloak_sub else "legacy"


class VenueCredential(models.Model):
    """Encrypted venue API keys. Plaintext exists only inside the decrypt call site."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="credentials")
    venue = models.CharField(max_length=32)
    label = models.CharField(max_length=64, default="main")
    ciphertext = models.BinaryField()
    key_hint = models.CharField(max_length=4, blank=True, default="")
    is_read_only = models.BooleanField(default=False)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_venuecredential"
        unique_together = [("user", "venue", "label")]

    def __str__(self) -> str:
        return f"{self.venue}:{self.label} (*{self.key_hint})"


class ControlAuditLog(models.Model):
    """Immutable log of bot control actions (start/pause/stop/liquidate/live gates)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="control_audit")
    bot_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=64)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_controlauditlog"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]
