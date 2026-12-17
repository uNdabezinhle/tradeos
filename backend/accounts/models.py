"""User identity, TOTP, venue credentials, control audit log."""

from __future__ import annotations

import uuid
from decimal import Decimal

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
    # Result of the last "Test connection" (Settings → API keys)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_detail = models.CharField(max_length=200, blank=True, default="")
    can_trade = models.BooleanField(null=True, blank=True)
    can_withdraw = models.BooleanField(null=True, blank=True)  # should always be False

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


class AuthSession(models.Model):
    """One email/password sign-in (a device). Revoking it ends that device's access."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_sessions")
    device = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.CharField(max_length=255, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_authsession"
        ordering = ["-last_seen_at"]
        indexes = [models.Index(fields=["user", "-last_seen_at"])]


class LoginEvent(models.Model):
    """Sign-in attempts, kept for the user's login history (successful and failed)."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE,
                             related_name="login_events")
    success = models.BooleanField(default=False)
    reason = models.CharField(max_length=32, blank=True, default="")
    device = models.CharField(max_length=64, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_loginevent"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]


class UserPreferences(models.Model):
    """How the app shows things and what new bots start with."""

    class Currency(models.TextChoices):
        USDT = "USDT", "USDT"
        ZAR = "ZAR", "ZAR"

    class Theme(models.TextChoices):
        DARK = "dark", "Dark"
        LIGHT = "light", "Light"
        SYSTEM = "system", "System"

    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True,
                                related_name="preferences")
    display_currency = models.CharField(max_length=4, choices=Currency.choices,
                                        default=Currency.USDT)
    timezone = models.CharField(max_length=64, default="Africa/Johannesburg")
    theme = models.CharField(max_length=8, choices=Theme.choices, default=Theme.DARK)
    compact_numbers = models.BooleanField(default=False)
    # Decimal places for prices and amounts in the app
    decimals = models.PositiveSmallIntegerField(
        default=4, choices=[(2, "2"), (4, "4"), (6, "6"), (8, "8")])
    default_venue = models.CharField(max_length=32, default="paper")
    default_interval = models.CharField(max_length=8, default="1h")
    default_allocation = models.DecimalField(max_digits=20, decimal_places=2,
                                             default=Decimal("1000"))
    default_stop_loss_pct = models.DecimalField(max_digits=6, decimal_places=2,
                                                null=True, blank=True)
    default_take_profit_pct = models.DecimalField(max_digits=6, decimal_places=2,
                                                  null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accounts_userpreferences"

