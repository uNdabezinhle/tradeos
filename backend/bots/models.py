"""Bot lifecycle, positions, immutable trades, equity snapshots."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Bot(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        RUNNING = "running", "Running"
        PAUSED = "paused", "Paused"
        STOPPED = "stopped", "Stopped"
        ERROR = "error", "Error"
        LIQUIDATING = "liquidating", "Liquidating"

    class ExecutionMode(models.TextChoices):
        SIMULATED = "simulated", "Simulated"
        SHADOW = "shadow", "Shadow"
        LIVE = "live", "Live"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bots"
    )
    name = models.CharField(max_length=128)
    venue = models.CharField(max_length=32, default="paper")
    symbol = models.CharField(max_length=32, default="BTC/USDT")
    interval = models.CharField(max_length=8, default="1h")
    strategy_key = models.CharField(max_length=64)
    strategy_params = models.JSONField(default=dict, blank=True)
    allocation = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    max_position_pct = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("25.00")
    )
    stop_loss_pct = models.DecimalField(
        max_digits=8, decimal_places=4, null=True, blank=True
    )
    take_profit_pct = models.DecimalField(
        max_digits=8, decimal_places=4, null=True, blank=True
    )
    max_daily_loss_pct = models.DecimalField(
        max_digits=8, decimal_places=4, null=True, blank=True
    )
    max_drawdown_pct = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("20.00")
    )
    execution_mode = models.CharField(
        max_length=16, choices=ExecutionMode.choices, default=ExecutionMode.SHADOW
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.DRAFT
    )
    peak_equity = models.DecimalField(
        max_digits=32, decimal_places=12, default=Decimal("0")
    )
    last_error = models.TextField(blank=True, default="")
    last_tick_at = models.DateTimeField(null=True, blank=True)
    # Two-way trading (futures/paper). leverage scales the position cap; spot = 1.
    allow_short = models.BooleanField(default=False)
    # Marketplace copy: the listing it came from, the commission rate agreed at
    # copy time (later rate changes don't apply), and the realised-PnL
    # high-water mark commission has already been charged up to.
    source_listing = models.ForeignKey(
        "marketplace.Listing", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="copies",
    )
    commission_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    commission_hwm = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    # Smarter exits (bots/exits.py). All optional.
    trailing_stop_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True,
                                            blank=True)
    breakeven_trigger_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True,
                                                blank=True)
    # [{"at_pct": 3, "sell_pct": 33}, ...]: partial take-profits of the opening size.
    take_profit_ladder = models.JSONField(default=list, blank=True)
    # News pause: no new entries this many minutes either side of a high-impact
    # event in these regions (markets.EconomicEvent). None = off.
    news_pause_minutes = models.PositiveIntegerField(null=True, blank=True)
    news_pause_regions = models.JSONField(default=list, blank=True)  # [] = all regions
    # Engine-managed state for stateful strategies (grid lots, reference price).
    strategy_state = models.JSONField(default=dict, blank=True)
    # Scalping: force an exit once a position has been open this long.
    max_hold_minutes = models.PositiveIntegerField(null=True, blank=True)
    leverage = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("1"))
    # Demo-first lifecycle (bots/graduation.py)
    demo_since = models.DateTimeField(null=True, blank=True)
    graduated_at = models.DateTimeField(null=True, blank=True)
    demoted_at = models.DateTimeField(null=True, blank=True)
    demotion_reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "bots_bot"
        indexes = [models.Index(fields=["owner", "status"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.execution_mode}/{self.status})"

    def clean(self):
        if self.execution_mode == self.ExecutionMode.LIVE:
            # Server gate enforced at serializer; model still defaults to shadow.
            pass


class Position(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bot = models.ForeignKey(Bot, on_delete=models.CASCADE, related_name="positions")
    symbol = models.CharField(max_length=32)
    quantity = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    average_entry = models.DecimalField(
        max_digits=32, decimal_places=12, default=Decimal("0")
    )
    realised_pnl = models.DecimalField(
        max_digits=32, decimal_places=12, default=Decimal("0")
    )
    opened_at = models.DateTimeField(null=True, blank=True)  # when it left flat
    # Simulated futures funding folded into realised_pnl, tracked for display.
    funding_pnl = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    # Smarter exits: best price since the position opened (trailing stop) and
    # {"initial": qty, "be": armed, "ladder": [steps done]}.
    extreme_price = models.DecimalField(max_digits=32, decimal_places=12, null=True,
                                        blank=True)
    exit_state = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "bots_position"
        unique_together = [("bot", "symbol")]
        # quantity < 0 is a short (futures / paper only). Spot venues are
        # still long-only: Bot.clean() and the serializer refuse allow_short there.


class Trade(models.Model):
    """Immutable fill record. Never update or delete (INV-6)."""

    class Side(models.TextChoices):
        BUY = "buy", "Buy"
        SELL = "sell", "Sell"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bot = models.ForeignKey(Bot, on_delete=models.CASCADE, related_name="trades")
    symbol = models.CharField(max_length=32)
    side = models.CharField(max_length=8, choices=Side.choices)
    quantity = models.DecimalField(max_digits=32, decimal_places=12)
    price = models.DecimalField(max_digits=32, decimal_places=12)
    fee = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    fee_asset = models.CharField(max_length=16, default="USDT")
    client_order_id = models.CharField(max_length=64, unique=True)
    signal_reason = models.TextField()
    execution_mode = models.CharField(max_length=16)
    executed_at = models.DateTimeField()
    # Rand per unit of the quote currency at fill time (tax reporting); null if unknown.
    fx_zar = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "bots_trade"
        ordering = ["-executed_at"]
        indexes = [models.Index(fields=["bot", "-executed_at"])]

    def save(self, *args, **kwargs):
        if self.pk and Trade.objects.filter(pk=self.pk).exists():
            raise ValidationError("Trade rows are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Trade rows cannot be deleted")


class EquitySnapshot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bot = models.ForeignKey(Bot, on_delete=models.CASCADE, related_name="equity_snapshots")
    equity = models.DecimalField(max_digits=32, decimal_places=12)
    cash = models.DecimalField(max_digits=32, decimal_places=12, default=Decimal("0"))
    mark_price = models.DecimalField(
        max_digits=32, decimal_places=12, null=True, blank=True
    )
    taken_at = models.DateTimeField()

    class Meta:
        db_table = "bots_equitysnapshot"
        ordering = ["taken_at"]
        indexes = [models.Index(fields=["bot", "-taken_at"])]


class RiskRejection(models.Model):
    """Surfaces why risk control blocked an order (FR-036)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bot = models.ForeignKey(Bot, on_delete=models.CASCADE, related_name="risk_rejections")
    reason = models.CharField(max_length=255)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "bots_riskrejection"
        ordering = ["-created_at"]


class AccountRiskGuard(models.Model):
    """Account-wide limits across all of a user's bots: daily loss, total
    exposure and number of running bots, plus the user's kill switch."""

    class Scope(models.TextChoices):
        LIVE = "live", "Live bots only"
        ALL = "all", "Live and demo bots"

    class OnTrip(models.TextChoices):
        BLOCK_ENTRIES = "block_entries", "Block new entries (keep exits running)"
        FLATTEN = "flatten", "Close every position and stop the bots"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="risk_guard")
    enabled = models.BooleanField(default=True)
    scope = models.CharField(max_length=8, choices=Scope.choices, default=Scope.LIVE)
    daily_loss_limit_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True,
                                               blank=True)
    daily_loss_limit_usd = models.DecimalField(max_digits=20, decimal_places=2, null=True,
                                               blank=True)
    max_exposure_usd = models.DecimalField(max_digits=20, decimal_places=2, null=True,
                                           blank=True)
    max_running_bots = models.PositiveIntegerField(null=True, blank=True)
    on_trip = models.CharField(max_length=16, choices=OnTrip.choices,
                               default=OnTrip.BLOCK_ENTRIES)
    # Daily-limit trips lock until local midnight; the kill switch until released.
    tripped_at = models.DateTimeField(null=True, blank=True)
    trip_reason = models.CharField(max_length=255, blank=True, default="")
    locked_until = models.DateTimeField(null=True, blank=True)
    kill_switch = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "bots_accountriskguard"


class CustomStrategy(models.Model):
    """A saved no-code rule set. Bots copy the rules into their params when
    created, so editing a saved strategy never changes a running bot."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="custom_strategies")
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=500, blank=True, default="")
    rules = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "bots_customstrategy"
        ordering = ["-updated_at"]


class WebhookEndpoint(models.Model):
    """A bot's TradingView alert URL. Only a hash of the secret token is kept."""

    bot = models.OneToOneField(Bot, on_delete=models.CASCADE, related_name="webhook")
    token_hash = models.CharField(max_length=64, unique=True)
    token_hint = models.CharField(max_length=8)  # last characters, to recognise it
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "bots_webhookendpoint"


class WebhookSignal(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        EXECUTED = "executed", "Executed"
        IGNORED = "ignored", "Ignored"
        REJECTED = "rejected", "Rejected"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bot = models.ForeignKey(Bot, on_delete=models.CASCADE, related_name="webhook_signals")
    action = models.CharField(max_length=16)
    external_id = models.CharField(max_length=64, blank=True, default="")
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RECEIVED)
    detail = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "bots_webhooksignal"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["bot", "-created_at"])]
