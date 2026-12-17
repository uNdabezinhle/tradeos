"""Auth endpoints: register, login, refresh, me, TOTP, credentials."""

from __future__ import annotations

import pyotp
from django.db import transaction
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from accounts.models import ControlAuditLog, VenueCredential
from accounts.serializers import (
    LoginSerializer,
    RegisterSerializer,
    UserSerializer,
    VenueCredentialSerializer,
)
from wallet.services import ensure_cash_account


def _legacy_disabled() -> Response | None:
    """Old email/password/TOTP endpoints answer 410 once Keycloak is the only login."""
    from django.conf import settings

    if getattr(settings, "LEGACY_AUTH_ENABLED", True):
        return None
    return Response(
        {"detail": "Sign in with your TRADΞOS ID.", "code": "use_keycloak"},
        status=status.HTTP_410_GONE,
    )


class AuthConfigView(APIView):
    """Public: tells the app which sign-in methods are on (no secrets)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    def get(self, request):
        from django.conf import settings

        keycloak = {"enabled": settings.KEYCLOAK_ENABLED}
        if settings.KEYCLOAK_ENABLED:
            from accounts.keycloak import issuer

            keycloak.update(
                {
                    "issuer": issuer(),
                    "realm": settings.KEYCLOAK_REALM,
                    "client_id": settings.KEYCLOAK_APP_CLIENT_ID,
                    "scopes": ["openid", "profile", "email"],
                }
            )
        return Response(
            {"keycloak": keycloak, "legacy_auth_enabled": settings.LEGACY_AUTH_ENABLED}
        )


class _SessionAwareRefreshSerializer(TokenRefreshSerializer):
    """Refuses refresh tokens whose device session was signed out."""

    def validate(self, attrs):
        from accounts.sessions import SID_CLAIM, is_revoked, touch

        sid = RefreshToken(attrs["refresh"]).get(SID_CLAIM)
        if is_revoked(sid):
            raise InvalidToken("This device was signed out.")
        data = super().validate(attrs)
        touch(sid, self.context.get("request"))
        return data


class LegacyTokenRefreshView(TokenRefreshView):
    serializer_class = _SessionAwareRefreshSerializer

    def post(self, request, *args, **kwargs):
        return _legacy_disabled() or super().post(request, *args, **kwargs)


def _tokens_for(user, request=None) -> dict:
    from accounts.sessions import tokens_for

    t = tokens_for(user, request)
    return {
        "access": str(t["access"]),
        "refresh": str(t["refresh"]),
        "user": UserSerializer(user).data,
    }


class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = None

    @transaction.atomic
    def post(self, request):
        if (gone := _legacy_disabled()) is not None:
            return gone
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = ser.save()
        ensure_cash_account(user)
        from billing.models import get_or_create_subscription

        get_or_create_subscription(user)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        if (gone := _legacy_disabled()) is not None:
            return gone
        from accounts.models import User
        from accounts.sessions import record_login

        ser = LoginSerializer(data=request.data, context={"request": request})
        if not ser.is_valid():
            errors = ser.errors
            email = str(request.data.get("email") or "").lower()
            who = User.objects.filter(email=email).first() if email else None
            if who is not None:
                needs_code = "totp" in errors and not request.data.get("totp")
                record_login(request, user=who, success=False,
                             reason="2fa_code_requested" if needs_code else "failed")
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        user = ser.validated_data["user"]
        record_login(request, user=user, success=True)
        return Response(_tokens_for(user, request))


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user


class TotpEnrolView(APIView):
    def post(self, request):
        if (gone := _legacy_disabled()) is not None:
            return gone
        user = request.user
        if user.keycloak_sub:
            return Response(
                {"detail": "Manage two-factor in Account settings.", "code": "use_keycloak"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if user.totp_enabled:
            return Response(
                {"detail": "TOTP is already enabled."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        secret = pyotp.random_base32()
        user.totp_secret = secret
        user.save(update_fields=["totp_secret"])
        uri = pyotp.totp.TOTP(secret).provisioning_uri(
            name=user.email, issuer_name="TRADΞOS"
        )
        return Response({"provisioning_uri": uri})


class TotpConfirmView(APIView):
    def post(self, request):
        if (gone := _legacy_disabled()) is not None:
            return gone
        code = request.data.get("code", "")
        user = request.user
        if not user.totp_secret:
            return Response(
                {"detail": "Enrol TOTP first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
            return Response(
                {"detail": "Invalid code."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from accounts.totp_recovery import generate_recovery_codes, hash_codes

        recovery = generate_recovery_codes(8)
        user.totp_enabled = True
        user.totp_recovery_hashes = hash_codes(recovery)
        user.save(update_fields=["totp_enabled", "totp_recovery_hashes"])
        ControlAuditLog.objects.create(
            user=user, action="totp.enabled", detail={"recovery_codes": len(recovery)}
        )
        # Plain recovery codes returned once only
        data = UserSerializer(user).data
        return Response({**data, "recovery_codes": recovery})


class CredentialListCreateView(generics.ListCreateAPIView):
    serializer_class = VenueCredentialSerializer

    def get_queryset(self):
        return VenueCredential.objects.filter(user=self.request.user)


class AccountDeleteView(APIView):
    """POPIA right of deletion (REG-024) — anonymise and deactivate."""

    def post(self, request):
        confirm = request.data.get("confirm") is True
        if not confirm:
            return Response(
                {
                    "detail": "Send {\"confirm\": true} to request account deletion.",
                    "note": "Trading history may be retained in anonymised form for legal obligations.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = request.user
        from django.utils import timezone

        from bots.models import Bot

        if user.keycloak_sub:
            # Remove the identity first: if that fails, nothing local changes
            from accounts.keycloak_admin import KeycloakAdminError, get_admin

            try:
                get_admin().delete_user(user.keycloak_sub)
            except KeycloakAdminError as exc:
                if exc.code != "idp_user_not_found":
                    return Response(
                        {"detail": "Could not delete your TRADΞOS ID. Try again shortly.",
                         "code": exc.code},
                        status=status.HTTP_502_BAD_GATEWAY,
                    )
            user.keycloak_sub = None

        Bot.objects.filter(owner=user, status=Bot.Status.RUNNING).update(
            status=Bot.Status.STOPPED
        )
        VenueCredential.objects.filter(user=user).delete()
        user.is_active = False
        user.deletion_requested_at = timezone.now()
        user.email = f"deleted-{user.id.hex[:12]}@invalid.local"
        user.full_name = ""
        user.totp_secret = ""
        user.totp_enabled = False
        user.totp_recovery_hashes = []
        user.live_trading_enabled = False
        user.set_unusable_password()
        user.save()
        ControlAuditLog.objects.create(
            user=user, action="account.deletion_requested", detail={}
        )
        return Response(
            {
                "detail": "Account deactivated and personal identifiers removed.",
                "status": "deleted",
            }
        )


class DataExportView(APIView):
    """POPIA right of access — export user-owned data as JSON."""

    def get(self, request):
        from bots.models import Bot, Trade

        bots = list(
            Bot.objects.filter(owner=request.user).values(
                "id", "name", "symbol", "strategy_key", "execution_mode", "status"
            )
        )
        trades = list(
            Trade.objects.filter(bot__owner=request.user)
            .order_by("-executed_at")[:500]
            .values(
                "symbol",
                "side",
                "quantity",
                "price",
                "fee",
                "signal_reason",
                "execution_mode",
                "executed_at",
            )
        )
        return Response(
            {
                "user": {
                    "email": request.user.email,
                    "full_name": request.user.full_name,
                    "country": request.user.country,
                    "date_joined": request.user.date_joined,
                },
                "bots": bots,
                "trades": [
                    {
                        **t,
                        "quantity": str(t["quantity"]),
                        "price": str(t["price"]),
                        "fee": str(t["fee"]),
                        "executed_at": t["executed_at"].isoformat()
                        if t.get("executed_at")
                        else None,
                    }
                    for t in trades
                ],
            }
        )


class EnableLiveTradingView(APIView):
    """
    User opt-in for live trading after TOTP (E8-01).
    Platform still requires LIVE_TRADING_ENABLED + LEGAL_LIVE_APPROVED.
    """

    def post(self, request):
        user = request.user
        if user.keycloak_sub:
            # Keycloak owns MFA: check the identity's credentials live
            from accounts.keycloak_admin import KeycloakAdminError, get_admin

            try:
                has_otp = get_admin().has_otp(user.keycloak_sub)
            except KeycloakAdminError as exc:
                return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
            if user.totp_enabled != has_otp:
                user.totp_enabled = has_otp
                user.save(update_fields=["totp_enabled"])
        if not user.totp_enabled:
            return Response(
                {
                    "detail": "Enable TOTP before activating live trading.",
                    "code": "totp_required",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        acknowledge = request.data.get("acknowledge_live_risk") is True
        if not acknowledge:
            return Response(
                {
                    "detail": (
                        "You must acknowledge that live trading can lose money and "
                        "that TRADΞOS does not guarantee returns."
                    ),
                    "code": "ack_required",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        from django.conf import settings

        if not getattr(settings, "LIVE_TRADING_ENABLED", False) or not getattr(
            settings, "LEGAL_LIVE_APPROVED", False
        ):
            return Response(
                {
                    "detail": (
                        "Live trading is not available on this platform yet "
                        "(legal/ops gate). Your acknowledgement was not stored as enabled."
                    ),
                    "code": "platform_live_disabled",
                    "live_trading_enabled": False,
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        user.live_trading_enabled = True
        user.save(update_fields=["live_trading_enabled"])
        ControlAuditLog.objects.create(
            user=user,
            action="user.live_trading_enabled",
            detail={"acknowledge_live_risk": True},
        )
        return Response(UserSerializer(user).data)


class CredentialHealthView(APIView):
    """Validate venue credentials can authenticate (E8-02)."""

    def post(self, request):
        venue = (request.data.get("venue") or "binance").lower()
        import asyncio

        from accounts.crypto import decrypt_credentials
        from bots.live_gates import LiveGateError, assert_credential_for_live
        from brokers.registry import build_adapter

        try:
            cred = assert_credential_for_live(request.user, venue)
        except LiveGateError as exc:
            # Still allow health for non-live path if key exists but read-only
            if exc.code == "credential_read_only":
                return Response(
                    {
                        "ok": False,
                        "code": exc.code,
                        "detail": str(exc),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {"ok": False, "code": exc.code, "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        secrets = decrypt_credentials(bytes(cred.ciphertext))
        from django.conf import settings

        if not getattr(settings, "LIVE_TRADING_ENABLED", False):
            # Structural check only — decrypt ok, key present
            return Response(
                {
                    "ok": True,
                    "venue": venue,
                    "key_hint": cred.key_hint,
                    "is_read_only": cred.is_read_only,
                    "detail": "Credentials present. Live network check deferred until LIVE_TRADING_ENABLED.",
                }
            )
        try:
            adapter = build_adapter(
                venue,
                "live",
                api_key=secrets["api_key"],
                api_secret=secrets["api_secret"],
                extra=secrets.get("extra"),
            )
            if hasattr(adapter, "health_check"):
                report = asyncio.run(adapter.health_check())
            else:
                bals = asyncio.run(adapter.get_balances())
                report = {"ok": True, "assets": list(bals.keys())[:10]}
            return Response(report)
        except Exception as exc:
            return Response(
                {"ok": False, "detail": str(exc)[:200]},
                status=status.HTTP_502_BAD_GATEWAY,
            )
