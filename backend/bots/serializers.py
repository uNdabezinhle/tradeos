"""Bot API serializers — money as strings (API spec)."""

from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from bots.models import Bot, EquitySnapshot, Trade
from bots.strategies import get_strategy


class DecimalStringField(serializers.DecimalField):
    def to_representation(self, value):
        if value is None:
            return None
        return str(value)


class BotSerializer(serializers.ModelSerializer):
    allocation = DecimalStringField(
        max_digits=32, decimal_places=12, required=False, default=Decimal("0")
    )
    max_position_pct = DecimalStringField(
        max_digits=8, decimal_places=4, required=False, default=Decimal("25.00")
    )
    stop_loss_pct = DecimalStringField(
        max_digits=8, decimal_places=4, required=False, allow_null=True
    )
    take_profit_pct = DecimalStringField(
        max_digits=8, decimal_places=4, required=False, allow_null=True
    )
    max_daily_loss_pct = DecimalStringField(
        max_digits=8, decimal_places=4, required=False, allow_null=True
    )
    max_drawdown_pct = DecimalStringField(
        max_digits=8, decimal_places=4, required=False, default=Decimal("20.00")
    )
    acknowledge_live_risk = serializers.BooleanField(write_only=True, required=False)
    # Start from one of the default indicator configurations (bots/presets.py);
    # any field sent explicitly overrides the preset's value.
    preset = serializers.CharField(write_only=True, required=False)
    # Start from a saved no-code strategy (bots/rules.py); its rules are copied in.
    custom_strategy_id = serializers.UUIDField(write_only=True, required=False)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        listing = getattr(instance, "source_listing", None)
        hidden = bool(listing and not listing.reveal_params and listing.owner_id != instance.owner_id)
        data["strategy_hidden"] = hidden
        pool = getattr(instance, "pool", None) if hasattr(instance, "pool") else None
        data["pool_id"] = str(pool.id) if pool else None
        if hidden:
            # A private marketplace strategy: copiers run it but don't see the settings.
            data["strategy_params"] = None
        if listing is not None:
            data["source_listing_title"] = listing.title
        return data

    def to_internal_value(self, data):
        key = data.get("preset") if hasattr(data, "get") else None
        if key:
            from bots.presets import PRESETS_BY_KEY, bot_fields

            if key not in PRESETS_BY_KEY:
                raise serializers.ValidationError(
                    {"preset": [f"Unknown preset. Choose one of: {', '.join(PRESETS_BY_KEY)}."]}
                )
            merged = {**bot_fields(key), **{k: v for k, v in data.items()}}
            data = merged
        cid = data.get("custom_strategy_id") if hasattr(data, "get") else None
        if cid:
            from bots.models import CustomStrategy

            request = self.context.get("request")
            saved = CustomStrategy.objects.filter(
                pk=cid, owner=getattr(request, "user", None)).first() if request else None
            if saved is None:
                raise serializers.ValidationError(
                    {"custom_strategy_id": ["Saved strategy not found."]})
            data = {**{k: v for k, v in data.items()},
                    "strategy_key": "custom_rules", "strategy_params": {"rules": saved.rules}}
        return super().to_internal_value(data)
    equity = serializers.SerializerMethodField()
    grid = serializers.SerializerMethodField()
    position_quantity = serializers.SerializerMethodField()
    unrealised_pnl = serializers.SerializerMethodField()
    realised_pnl = serializers.SerializerMethodField()

    class Meta:
        model = Bot
        fields = (
            "id",
            "name",
            "venue",
            "symbol",
            "interval",
            "strategy_key",
            "strategy_params",
            "allocation",
            "max_position_pct",
            "stop_loss_pct",
            "take_profit_pct",
            "max_daily_loss_pct",
            "max_drawdown_pct",
            "execution_mode",
            "allow_short",
            "leverage",
            "max_hold_minutes",
            "source_listing",
            "commission_pct",
            "acknowledge_live_risk",
            "preset",
            "custom_strategy_id",
            "status",
            "last_error",
            "last_tick_at",
            "demo_since",
            "graduated_at",
            "demoted_at",
            "demotion_reason",
            "trailing_stop_pct",
            "breakeven_trigger_pct",
            "take_profit_ladder",
            "news_pause_minutes",
            "news_pause_regions",
            "equity",
            "grid",
            "position_quantity",
            "unrealised_pnl",
            "realised_pnl",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "source_listing",
            "commission_pct",
            "status",
            "last_error",
            "last_tick_at",
            "demo_since",
            "graduated_at",
            "demoted_at",
            "demotion_reason",
            "equity",
            "position_quantity",
            "unrealised_pnl",
            "realised_pnl",
            "created_at",
            "updated_at",
        )

    def _pos(self, obj):
        return obj.positions.first()

    def _mark_price(self, obj) -> Decimal | None:
        snap = obj.equity_snapshots.order_by("-taken_at").first()
        if snap and snap.mark_price is not None:
            return snap.mark_price
        return None

    def get_position_quantity(self, obj):
        pos = self._pos(obj)
        return str(pos.quantity) if pos else "0"

    def get_realised_pnl(self, obj):
        pos = self._pos(obj)
        return str(pos.realised_pnl) if pos else "0"

    def get_unrealised_pnl(self, obj):
        pos = self._pos(obj)
        if not pos or pos.quantity == 0 or pos.average_entry <= 0:
            return "0"
        mark = self._mark_price(obj)
        if mark is None:
            return "0"
        return str((mark - pos.average_entry) * pos.quantity)

    def get_grid(self, obj):
        if obj.strategy_key != "grid":
            return None
        from bots.grid import describe

        try:
            return describe(obj.strategy_state or {}, obj.strategy_params or {})
        except Exception:
            return {"active": False}

    def get_equity(self, obj):
        """Latest snapshot equity, else allocation + unrealised + realised."""
        snap = obj.equity_snapshots.order_by("-taken_at").first()
        if snap is not None:
            return str(snap.equity)
        pos = self._pos(obj)
        realised = pos.realised_pnl if pos else Decimal("0")
        unrealised = Decimal(self.get_unrealised_pnl(obj))
        return str((obj.allocation or Decimal("0")) + unrealised + realised)

    def validate(self, attrs):
        mode = attrs.get(
            "execution_mode",
            getattr(self.instance, "execution_mode", Bot.ExecutionMode.SHADOW),
        )
        currently_live = getattr(self.instance, "execution_mode", None) == Bot.ExecutionMode.LIVE
        if mode == Bot.ExecutionMode.LIVE and not currently_live:
            # Demo-first: a bot reaches the real account only via /promote/,
            # after its demo record passes the graduation checks.
            raise serializers.ValidationError(
                {
                    "execution_mode": [
                        "New bots start on the demo wallet. Once the bot's demo record "
                        "passes the graduation checks, promote it to live from the bot page."
                    ]
                }
            )
        if mode == Bot.ExecutionMode.LIVE:
            if not attrs.get("acknowledge_live_risk") and not getattr(
                self.instance, "execution_mode", None
            ) == Bot.ExecutionMode.LIVE:
                raise serializers.ValidationError(
                    {
                        "acknowledge_live_risk": [
                            "Live trading requires explicit risk acknowledgement."
                        ]
                    }
                )
            from bots.live_gates import LiveGateError, assert_user_can_use_live

            try:
                assert_user_can_use_live(self.context["request"].user)
            except LiveGateError as exc:
                raise serializers.ValidationError({"execution_mode": [str(exc)]}) from exc

        strategy_key = attrs.get(
            "strategy_key", getattr(self.instance, "strategy_key", None)
        )
        params = attrs.get(
            "strategy_params",
            getattr(self.instance, "strategy_params", {}) if self.instance else {},
        )
        if strategy_key:
            try:
                strategy = get_strategy(strategy_key)
                attrs["strategy_params"] = strategy.validate_params(params or {})
            except ValueError as exc:
                raise serializers.ValidationError({"strategy_params": [str(exc)]}) from exc

        self._validate_two_way(attrs, strategy_key)
        self._validate_scalping(attrs)
        self._validate_grid(attrs, strategy_key)
        self._validate_exits(attrs)

        # Tier limits
        user = self.context["request"].user
        venue = attrs.get("venue", getattr(self.instance, "venue", "paper") if self.instance else "paper")
        if self.instance is None:
            from billing.enforcement import TierLimitError, assert_can_create_bot

            try:
                assert_can_create_bot(user, execution_mode=mode, venue=venue,
                                      interval=attrs.get("interval", "1h"))
            except TierLimitError as exc:
                raise serializers.ValidationError({"detail": [str(exc)]}) from exc
        elif "interval" in attrs and attrs["interval"] != self.instance.interval:
            from billing.payments import PaymentRequired, assert_interval_allowed

            try:
                assert_interval_allowed(user, attrs["interval"])
            except PaymentRequired as exc:
                raise serializers.ValidationError({"interval": [str(exc)]}) from exc
        return attrs

    def _validate_exits(self, attrs):
        from bots.exits import clean_ladder

        errors = {}
        if "take_profit_ladder" in attrs:
            try:
                attrs["take_profit_ladder"] = clean_ladder(attrs["take_profit_ladder"])
            except ValueError as exc:
                errors["take_profit_ladder"] = [str(exc)]
        if attrs.get("news_pause_minutes") is not None and not (
                5 <= attrs["news_pause_minutes"] <= 24 * 60):
            errors["news_pause_minutes"] = ["Between 5 and 1440 minutes."]
        if "news_pause_regions" in attrs:
            regions = attrs["news_pause_regions"] or []
            if not isinstance(regions, list) or not set(regions) <= {"ZA", "US", "GLOBAL"}:
                errors["news_pause_regions"] = ["Use any of ZA, US, GLOBAL (empty = all)."]
        for name, hi in (("trailing_stop_pct", 50), ("breakeven_trigger_pct", 100)):
            v = attrs.get(name)
            if v is not None and not (Decimal("0.1") <= v <= hi):
                errors[name] = [f"Between 0.1 and {hi}."]
        if errors:
            raise serializers.ValidationError(errors)

    def _validate_grid(self, attrs, strategy_key):
        """Grid lines must be further apart than a round trip costs."""
        if strategy_key != "grid":
            return
        from bots.grid import spacing_pct
        from brokers.markets import ROUND_TRIP_COST_PCT

        inst = self.instance

        def cur(name, default=None):
            return attrs.get(name, getattr(inst, name, default) if inst else default)

        if cur("allow_short", False):
            raise serializers.ValidationError({"allow_short": ["Grid bots are long-only."]})
        venue = cur("venue", "paper")
        cost = ROUND_TRIP_COST_PCT.get(venue, Decimal("0.2"))
        gap = spacing_pct(attrs.get("strategy_params") or {})
        if gap < cost * 2:
            raise serializers.ValidationError({"strategy_params": [
                f"Grid lines are only {gap:.2f}% apart; on {venue} a round trip costs about "
                f"{cost}%, so use fewer levels or a wider range (at least {cost * 2}% apart)."
            ]})

    def _validate_scalping(self, attrs):
        """1m/5m bots need tight exits, and a take-profit that clears trading
        costs; otherwise fees eat every win."""
        from brokers.markets import (
            ALLOWED_INTERVALS,
            ROUND_TRIP_COST_PCT,
            SCALP_INTERVALS,
            SCALP_MIN_EDGE_MULTIPLE,
        )

        inst = self.instance

        def cur(name, default=None):
            return attrs.get(name, getattr(inst, name, default) if inst else default)

        interval = cur("interval", "1h")
        errors = {}
        if interval not in ALLOWED_INTERVALS:
            errors["interval"] = [f"Interval must be one of {', '.join(ALLOWED_INTERVALS)}."]
        hold = cur("max_hold_minutes")
        if hold is not None and not (1 <= int(hold) <= 1440):
            errors["max_hold_minutes"] = ["Max hold must be between 1 and 1440 minutes."]
        if interval in SCALP_INTERVALS and not errors:
            stop, take = cur("stop_loss_pct"), cur("take_profit_pct")
            if stop is None:
                errors["stop_loss_pct"] = ["Scalping bots (1m/5m) need a stop-loss."]
            if take is None:
                errors["take_profit_pct"] = ["Scalping bots (1m/5m) need a take-profit."]
            else:
                venue = cur("venue", "paper")
                cost = ROUND_TRIP_COST_PCT.get(venue, Decimal("0.2"))
                floor = cost * SCALP_MIN_EDGE_MULTIPLE
                if Decimal(str(take)) < floor:
                    errors["take_profit_pct"] = [
                        f"On {venue} a round trip costs about {cost}% in fees and spread, so a "
                        f"scalping take-profit must be at least {floor}%."
                    ]
        if errors:
            raise serializers.ValidationError(errors)

    def _validate_two_way(self, attrs, strategy_key):
        """Shorts and leverage only where the venue supports them, with a
        stop-loss that fires before the liquidation guard."""
        from bots.risk import LIQUIDATION_GUARD_SHARE
        from brokers.markets import LEVERAGE_VENUES, MAX_LEVERAGE, SHORT_VENUES

        inst = self.instance

        def cur(name, default=None):
            return attrs.get(name, getattr(inst, name, default) if inst else default)

        venue = cur("venue", "paper")
        allow_short = bool(cur("allow_short", False))
        leverage = Decimal(str(cur("leverage", Decimal("1")) or "1"))
        stop = cur("stop_loss_pct", Decimal("5"))
        errors = {}
        if allow_short and venue not in SHORT_VENUES:
            errors["allow_short"] = [
                f"Short trades need a futures venue ({', '.join(sorted(SHORT_VENUES))}); "
                f"spot '{venue}' can only sell what the bot owns."
            ]
        if allow_short and strategy_key:
            if not get_strategy(strategy_key).supports_short:
                errors["allow_short"] = [f"Strategy '{strategy_key}' doesn't trade short."]
        if leverage < 1 or leverage > MAX_LEVERAGE:
            errors["leverage"] = [f"Leverage must be between 1 and {MAX_LEVERAGE}."]
        elif leverage > 1 and venue not in LEVERAGE_VENUES:
            errors["leverage"] = ["Leverage is only available on futures venues."]
        if (allow_short or leverage > 1) and not errors:
            if stop is None:
                errors["stop_loss_pct"] = ["A stop-loss is required for short or leveraged bots."]
            else:
                guard = LIQUIDATION_GUARD_SHARE * Decimal("100") / leverage
                if Decimal(str(stop)) >= guard:
                    errors["stop_loss_pct"] = [
                        f"At {leverage}x the stop-loss must be below {guard:.2f}% "
                        "so it fires before the liquidation guard."
                    ]
        if errors:
            raise serializers.ValidationError(errors)

    def create(self, validated_data):
        validated_data.pop("acknowledge_live_risk", None)
        validated_data.pop("preset", None)
        validated_data.pop("custom_strategy_id", None)
        # Default SHADOW (FR-023)
        validated_data.setdefault("execution_mode", Bot.ExecutionMode.SHADOW)
        from django.utils import timezone

        validated_data["demo_since"] = timezone.now()
        validated_data["owner"] = self.context["request"].user
        # Capital moves only via wallet.allocate (ledger). Field starts at zero.
        validated_data["allocation"] = Decimal("0")
        return super().create(validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("acknowledge_live_risk", None)
        validated_data.pop("preset", None)
        validated_data.pop("custom_strategy_id", None)
        if hasattr(instance, "competition_entry"):
            frozen = {"strategy_key", "strategy_params", "interval", "symbol", "venue",
                      "stop_loss_pct", "take_profit_pct", "max_position_pct", "max_drawdown_pct",
                      "max_hold_minutes", "allow_short", "leverage", "allocation",
                      "trailing_stop_pct", "breakeven_trigger_pct", "take_profit_ladder",
                      "news_pause_minutes", "news_pause_regions",
                      "execution_mode"}
            if any(f in validated_data and validated_data[f] != getattr(instance, f)
                   for f in frozen):
                raise serializers.ValidationError(
                    {"detail": ["Competition bots can't be changed while entered."]})
        if hasattr(instance, "pool"):
            locked = {"strategy_key", "strategy_params", "interval", "symbol", "venue",
                      "stop_loss_pct", "take_profit_pct", "max_position_pct", "max_drawdown_pct",
                      "max_hold_minutes", "allow_short", "leverage", "allocation",
                      "trailing_stop_pct", "breakeven_trigger_pct", "take_profit_ladder",
                      "news_pause_minutes", "news_pause_regions",
                      "execution_mode"}
            changed = [f for f in locked if f in validated_data
                       and validated_data[f] != getattr(instance, f)]
            if changed:
                raise serializers.ValidationError(
                    {f: ["This bot belongs to a pool; change it through a members' vote."]
                     for f in changed}
                )
        listing = instance.source_listing
        if listing and not listing.reveal_params:
            locked = {"strategy_key", "strategy_params", "interval", "symbol", "venue"}
            changed = [f for f in locked if f in validated_data
                       and validated_data[f] != getattr(instance, f)]
            if changed:
                raise serializers.ValidationError(
                    {f: ["Set by the marketplace strategy you copied; it can't be changed."]
                     for f in changed}
                )
        if instance.status == Bot.Status.RUNNING:
            # Only risk limits editable while paused (E4-05)
            raise serializers.ValidationError(
                {"detail": "Stop or pause the bot before editing."}
            )
        return super().update(instance, validated_data)


class TradeSerializer(serializers.ModelSerializer):
    quantity = DecimalStringField(max_digits=32, decimal_places=12)
    price = DecimalStringField(max_digits=32, decimal_places=12)
    fee = DecimalStringField(max_digits=32, decimal_places=12)

    class Meta:
        model = Trade
        fields = (
            "id",
            "symbol",
            "side",
            "quantity",
            "price",
            "fee",
            "fee_asset",
            "signal_reason",
            "execution_mode",
            "executed_at",
            "client_order_id",
        )


    def to_representation(self, instance):
        data = super().to_representation(instance)
        from marketplace.services import redact_reason, strategy_hidden

        if strategy_hidden(instance.bot):
            data["signal_reason"] = redact_reason(data["signal_reason"])
        return data


class EquitySerializer(serializers.ModelSerializer):
    equity = DecimalStringField(max_digits=32, decimal_places=12)

    class Meta:
        model = EquitySnapshot
        fields = ("equity", "taken_at", "mark_price")


class CustomStrategySerializer(serializers.ModelSerializer):
    explain = serializers.SerializerMethodField()

    class Meta:
        from bots.models import CustomStrategy

        model = CustomStrategy
        fields = ("id", "name", "description", "rules", "explain", "created_at", "updated_at")
        read_only_fields = ("id", "explain", "created_at", "updated_at")

    def get_explain(self, obj) -> dict:
        from bots.rules import explain

        try:
            return explain(obj.rules)
        except Exception:
            return {}

    def validate_rules(self, value):
        from bots.rules import RuleError, validate_rules

        try:
            return validate_rules(value)
        except RuleError as exc:
            raise serializers.ValidationError(str(exc)) from exc
