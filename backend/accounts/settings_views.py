"""Settings API: preferences, signed-in devices, login history, live-trading
checklist, and per-key actions (test / replace / delete)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from zoneinfo import available_timezones

from django.conf import settings
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import (
    AuthSession,
    ControlAuditLog,
    LoginEvent,
    UserPreferences,
    VenueCredential,
)
from accounts.sessions import SID_CLAIM, active_sessions, revoke


def _audit(user, action: str, detail: dict | None = None) -> None:
    ControlAuditLog.objects.create(user=user, action=action, detail=detail or {})


# ------------------------------------------------------------------ preferences
class PreferencesSerializer(serializers.ModelSerializer):
    # Latest USDT→ZAR mid from the Luno/Binance premium tracker, for ZAR display
    usdtzar = serializers.SerializerMethodField()

    class Meta:
        model = UserPreferences
        fields = (
            "display_currency", "decimals", "timezone", "theme", "compact_numbers",
            "default_venue", "default_interval", "default_allocation",
            "default_stop_loss_pct", "default_take_profit_pct", "updated_at", "usdtzar",
        )
        read_only_fields = ("updated_at", "usdtzar")

    def get_usdtzar(self, obj):
        from datetime import timedelta

        from markets.models import PremiumSample

        row = (PremiumSample.objects
               .filter(taken_at__gte=timezone.now() - timedelta(hours=6))
               .order_by("-taken_at").values("usdtzar_bid", "usdtzar_ask").first())
        if not row:
            return None
        return str(((row["usdtzar_bid"] + row["usdtzar_ask"]) / 2).quantize(Decimal("0.0001")))

    def validate_timezone(self, v):
        if v not in available_timezones():
            raise serializers.ValidationError("Unknown time zone.")
        return v

    def validate_default_venue(self, v):
        from brokers.markets import VENUE_LABELS

        v = (v or "").lower()
        if v not in VENUE_LABELS:
            raise serializers.ValidationError("Unknown venue.")
        return v

    def validate_default_interval(self, v):
        from brokers.markets import ALLOWED_INTERVALS

        if v not in ALLOWED_INTERVALS:
            raise serializers.ValidationError(f"Use one of {', '.join(ALLOWED_INTERVALS)}.")
        return v

    def validate_default_allocation(self, v):
        if v is None or v <= 0 or v > Decimal("10000000"):
            raise serializers.ValidationError("Must be more than 0.")
        return v

    def _pct(self, v, hi):
        if v is not None and not (Decimal("0") < v <= Decimal(hi)):
            raise serializers.ValidationError(f"Between 0 and {hi}%, or empty for none.")
        return v

    def validate_default_stop_loss_pct(self, v):
        return self._pct(v, "50")

    def validate_default_take_profit_pct(self, v):
        return self._pct(v, "500")


class PreferencesView(generics.RetrieveUpdateAPIView):
    serializer_class = PreferencesSerializer
    http_method_names = ["get", "patch"]

    def get_object(self):
        prefs, _ = UserPreferences.objects.get_or_create(user=self.request.user)
        return prefs


# ------------------------------------------------------------- devices / history
def _current_sid(request) -> str | None:
    auth = request.auth
    try:
        return str(auth.get(SID_CLAIM)) if auth is not None and auth.get(SID_CLAIM) else None
    except AttributeError:
        return None


def _session_row(s: AuthSession, current: str | None) -> dict:
    return {
        "id": str(s.id),
        "device": s.device or "Unknown device",
        "ip_address": s.ip_address,
        "signed_in_at": s.created_at,
        "last_active_at": s.last_seen_at,
        "current": str(s.id) == current,
    }


class DeviceSessionsView(APIView):
    """Devices signed in with email/password (TRADΞOS ID accounts use /account/sessions/)."""

    def get(self, request):
        current = _current_sid(request)
        rows = [_session_row(s, current) for s in active_sessions(request.user)]
        rows.sort(key=lambda r: (not r["current"], -r["last_active_at"].timestamp()))
        return Response({
            "sessions": rows,
            "current_tracked": current is not None,
        })


class DeviceSessionDetailView(APIView):
    def delete(self, request, session_id):
        s = AuthSession.objects.filter(id=session_id, user=request.user).first()
        if s is None:
            return Response({"detail": "Device not found."}, status=404)
        revoke(s)
        _audit(request.user, "account.device_signed_out",
               {"device": s.device, "current": str(s.id) == _current_sid(request)})
        return Response(status=status.HTTP_204_NO_CONTENT)


class SignOutOtherDevicesView(APIView):
    def post(self, request):
        current = _current_sid(request)
        n = 0
        for s in active_sessions(request.user):
            if str(s.id) != current:
                revoke(s)
                n += 1
        _audit(request.user, "account.other_devices_signed_out", {"count": n})
        return Response({"signed_out": n})


class SignOutView(APIView):
    """Ends this device's session (the app calls it on Sign out)."""

    def post(self, request):
        current = _current_sid(request)
        if current:
            s = AuthSession.objects.filter(id=current, user=request.user).first()
            if s is not None:
                revoke(s)
        return Response(status=status.HTTP_204_NO_CONTENT)


class LoginHistoryView(APIView):
    def get(self, request):
        rows = LoginEvent.objects.filter(user=request.user)[:20]
        return Response([
            {
                "at": e.created_at,
                "success": e.success,
                "reason": e.reason,
                "device": e.device or "Unknown device",
                "ip_address": e.ip_address,
            }
            for e in rows
        ])


# ------------------------------------------------------------ live checklist
class LiveStatusView(APIView):
    """What's done and what still blocks live trading, in plain words."""

    def get(self, request):
        user = request.user
        trade_key = VenueCredential.objects.filter(user=user, is_read_only=False).exists()
        items = [
            {
                "key": "platform",
                "label": "Live trading switched on for this server",
                "done": bool(getattr(settings, "LIVE_TRADING_ENABLED", False)),
                "who": "platform",
                "hint": "Off while TRADΞOS runs in demo mode. Nothing you can change.",
            },
            {
                "key": "legal",
                "label": "Legal approval for live trading",
                "done": bool(getattr(settings, "LEGAL_LIVE_APPROVED", False)),
                "who": "platform",
                "hint": "Waiting on legal sign-off. Nothing you can change.",
            },
            {
                "key": "two_factor",
                "label": "Two-factor sign-in on your account",
                "done": bool(user.totp_enabled),
                "who": "you",
                "hint": "Set up an authenticator app in Account & security.",
            },
            {
                "key": "trade_key",
                "label": "An exchange API key that can trade",
                "done": trade_key,
                "who": "you",
                "hint": "Add a key with trading allowed (never withdrawals) in API keys.",
            },
            {
                "key": "acknowledged",
                "label": "You accepted the live-trading risk notice",
                "done": bool(user.live_trading_enabled),
                "who": "you",
                "hint": "Available once two-factor is on.",
            },
        ]
        ready = all(i["done"] for i in items)
        can_acknowledge = bool(user.totp_enabled) and not user.live_trading_enabled
        return Response({
            "ready": ready,
            "items": items,
            "can_acknowledge": can_acknowledge,
            "testnet": bool(getattr(settings, "BINANCE_TESTNET", True)),
        })


# ----------------------------------------------------------- API key actions
class CredentialUpdateSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=64, required=False)
    is_read_only = serializers.BooleanField(required=False)
    api_key = serializers.CharField(required=False, write_only=True)
    api_secret = serializers.CharField(required=False, write_only=True)

    def validate(self, attrs):
        if ("api_key" in attrs) != ("api_secret" in attrs):
            raise serializers.ValidationError("Send both api_key and api_secret to replace a key.")
        return attrs


class CredentialDetailView(APIView):
    def _get(self, request, cred_id):
        return VenueCredential.objects.filter(id=cred_id, user=request.user).first()

    def patch(self, request, cred_id):
        from accounts.crypto import decrypt_credentials, encrypt_credentials, key_hint
        from accounts.serializers import VenueCredentialSerializer

        cred = self._get(request, cred_id)
        if cred is None:
            return Response({"detail": "Key not found."}, status=404)
        ser = CredentialUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        fields = []
        if "label" in data:
            label = data["label"].strip() or "main"
            clash = VenueCredential.objects.filter(
                user=request.user, venue=cred.venue, label=label).exclude(id=cred.id).exists()
            if clash:
                return Response({"label": ["You already have a key with that name."]}, status=400)
            cred.label = label
            fields.append("label")
        if "is_read_only" in data:
            cred.is_read_only = data["is_read_only"]
            fields.append("is_read_only")
        if "api_key" in data:
            extra = decrypt_credentials(bytes(cred.ciphertext)).get("extra")
            cred.ciphertext = encrypt_credentials(data["api_key"], data["api_secret"], extra)
            cred.key_hint = key_hint(data["api_key"])
            cred.last_tested_at = None
            cred.last_test_ok = None
            cred.last_test_detail = ""
            cred.can_trade = None
            cred.can_withdraw = None
            fields += ["ciphertext", "key_hint", "last_tested_at", "last_test_ok",
                       "last_test_detail", "can_trade", "can_withdraw"]
        if fields:
            cred.save(update_fields=fields)
            _audit(request.user, "credential.updated",
                   {"venue": cred.venue, "label": cred.label,
                    "replaced_key": "api_key" in data})
        return Response(VenueCredentialSerializer(cred).data)

    def delete(self, request, cred_id):
        from bots.models import Bot

        cred = self._get(request, cred_id)
        if cred is None:
            return Response({"detail": "Key not found."}, status=404)
        live_bots = Bot.objects.filter(
            owner=request.user, venue=cred.venue, execution_mode="live",
            status__in=["running", "paused"],
        )
        others = VenueCredential.objects.filter(
            user=request.user, venue=cred.venue).exclude(id=cred.id).exists()
        if live_bots.exists() and not others:
            return Response(
                {"detail": "Stop your live bots on this exchange before deleting its only key.",
                 "code": "key_in_use"},
                status=status.HTTP_409_CONFLICT,
            )
        _audit(request.user, "credential.deleted", {"venue": cred.venue, "label": cred.label})
        cred.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CredentialTestView(APIView):
    """Read-only connection test. Never places orders. Warns if the key can withdraw."""

    def post(self, request, cred_id):
        from accounts.crypto import decrypt_credentials
        from accounts.key_check import check_key

        cred = VenueCredential.objects.filter(id=cred_id, user=request.user).first()
        if cred is None:
            return Response({"detail": "Key not found."}, status=404)
        secrets = decrypt_credentials(bytes(cred.ciphertext))
        try:
            result = asyncio.run(asyncio.wait_for(check_key(cred.venue, secrets), 25))
        except TimeoutError:
            result = {"ok": False, "detail": "The exchange didn't answer in time."}
        if result.get("ok") is not None:
            cred.last_tested_at = timezone.now()
            cred.last_test_ok = bool(result["ok"])
            cred.last_test_detail = str(result.get("detail") or "")[:200]
            cred.can_trade = result.get("can_trade")
            cred.can_withdraw = result.get("can_withdraw")
            cred.save(update_fields=["last_tested_at", "last_test_ok", "last_test_detail",
                                     "can_trade", "can_withdraw"])
        warnings = []
        if result.get("can_withdraw"):
            warnings.append("This key can withdraw funds. Create a new key with withdrawals "
                            "turned off on the exchange, replace it here, then delete the old one.")
        if result.get("can_trade") is False and not cred.is_read_only:
            warnings.append("The exchange says this key can't trade. Mark it read-only, "
                            "or enable trading for it on the exchange.")
        result["warnings"] = warnings
        return Response(result)
