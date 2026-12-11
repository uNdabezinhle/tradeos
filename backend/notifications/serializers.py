from __future__ import annotations

from rest_framework import serializers

from notifications.models import DEFAULT_EVENTS, Kind, Notification, NotificationPreference


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "kind", "title", "body", "data", "read_at", "created_at")


class PreferenceSerializer(serializers.ModelSerializer):
    telegram_linked = serializers.SerializerMethodField()
    push_devices = serializers.SerializerMethodField()
    effective = serializers.SerializerMethodField()
    kinds = serializers.SerializerMethodField()

    class Meta:
        model = NotificationPreference
        fields = ("email_enabled", "telegram_enabled", "telegram_linked", "push_enabled",
                  "push_devices", "events", "effective", "kinds")
        read_only_fields = ("telegram_linked", "push_devices", "effective", "kinds")

    def get_telegram_linked(self, obj) -> bool:
        return bool(obj.telegram_chat_id)

    def get_push_devices(self, obj) -> int:
        return obj.user.push_devices.count()

    def get_effective(self, obj) -> dict:
        return {ch: {k: obj.wants(ch, k) for k in Kind.values} for ch in DEFAULT_EVENTS}

    def get_kinds(self, obj) -> list:
        return [{"key": k, "label": label} for k, label in Kind.choices]

    def validate_events(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object.")
        clean = {}
        for ch, kinds in value.items():
            if ch not in DEFAULT_EVENTS or not isinstance(kinds, dict):
                raise serializers.ValidationError(f"Unknown channel {ch!r}.")
            clean[ch] = {k: bool(v) for k, v in kinds.items() if k in Kind.values}
        return clean

    def validate(self, attrs):
        if attrs.get("telegram_enabled") and not (self.instance and self.instance.telegram_chat_id):
            raise serializers.ValidationError(
                {"telegram_enabled": "Link Telegram first."})
        return attrs

    def update(self, instance, validated):
        if "events" in validated:
            merged = dict(instance.events or {})
            for ch, kinds in validated.pop("events").items():
                merged[ch] = {**merged.get(ch, {}), **kinds}
            instance.events = merged
        return super().update(instance, validated)
