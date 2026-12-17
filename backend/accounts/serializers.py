"""Auth and credential serializers."""

from __future__ import annotations

from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from accounts.crypto import encrypt_credentials, key_hint
from accounts.models import User, VenueCredential


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "country",
            "totp_enabled",
            "live_trading_enabled",
            "date_joined",
            "auth_provider",
        )
        read_only_fields = fields


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=12)
    full_name = serializers.CharField(required=False, allow_blank=True, default="")
    country = serializers.CharField(max_length=2, default="ZA")

    def validate_email(self, value: str) -> str:
        if User.objects.filter(email__iexact=value).exists():
            # Deliberately generic — do not confirm account existence at login;
            # at register a 400 is fine but avoid leaking via timing if possible.
            raise serializers.ValidationError("Unable to register with this email.")
        return value.lower()

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def create(self, validated_data):
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            full_name=validated_data.get("full_name", ""),
            country=validated_data.get("country", "ZA"),
        )
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    totp = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        email = attrs["email"].lower()
        password = attrs["password"]
        user = authenticate(
            request=self.context.get("request"),
            username=email,
            password=password,
        )
        if user is None:
            raise serializers.ValidationError(
                {"detail": "Invalid credentials."}
            )
        if not user.is_active:
            raise serializers.ValidationError({"detail": "Invalid credentials."})
        if user.totp_enabled:
            code = attrs.get("totp") or ""
            if not code:
                raise serializers.ValidationError(
                    {"totp": ["Enter the 6-digit code from your authenticator app."]}
                )
            import pyotp

            from accounts.totp_recovery import verify_and_consume

            ok = pyotp.TOTP(user.totp_secret).verify(code, valid_window=1)
            if not ok:
                # Allow one-time recovery codes (hex format)
                ok = verify_and_consume(user, code)
            if not ok:
                raise serializers.ValidationError({"detail": "Invalid credentials."})
        attrs["user"] = user
        return attrs


class VenueCredentialSerializer(serializers.ModelSerializer):
    api_key = serializers.CharField(write_only=True)
    api_secret = serializers.CharField(write_only=True)
    # Venue settings that aren't keys, stored encrypted with them. MetaTrader:
    # {"region": "new-york", "symbol_suffix": ".m"}.
    extra = serializers.DictField(write_only=True, required=False)

    class Meta:
        model = VenueCredential
        fields = (
            "id",
            "venue",
            "label",
            "api_key",
            "api_secret",
            "extra",
            "key_hint",
            "is_read_only",
            "last_used_at",
            "created_at",
            "last_tested_at",
            "last_test_ok",
            "last_test_detail",
            "can_trade",
            "can_withdraw",
        )
        read_only_fields = ("id", "key_hint", "last_used_at", "created_at", "last_tested_at",
                            "last_test_ok", "last_test_detail", "can_trade", "can_withdraw")

    def validate(self, attrs):
        attrs["venue"] = attrs.get("venue", "").lower()
        extra = attrs.get("extra") or {}
        if attrs["venue"] == "metatrader":
            import re

            region = str(extra.get("region") or "new-york")
            if not re.match(r"^[a-z][a-z0-9-]{1,30}$", region):
                raise serializers.ValidationError({"extra": ["Invalid MetaApi region."]})
            suffix = str(extra.get("symbol_suffix") or "")
            if len(suffix) > 8 or not re.match(r"^[A-Za-z0-9._-]*$", suffix):
                raise serializers.ValidationError({"extra": ["Invalid symbol suffix."]})
            attrs["extra"] = {"region": region, "symbol_suffix": suffix}
        elif extra:
            attrs["extra"] = {str(k)[:32]: str(v)[:64] for k, v in list(extra.items())[:5]}
        return attrs

    def create(self, validated_data):
        api_key = validated_data.pop("api_key")
        api_secret = validated_data.pop("api_secret")
        extra = validated_data.pop("extra", None)
        user = self.context["request"].user
        return VenueCredential.objects.create(
            user=user,
            ciphertext=encrypt_credentials(api_key, api_secret, extra),
            key_hint=key_hint(api_key),
            **validated_data,
        )
