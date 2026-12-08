"""
In-app account management for Keycloak users: profile, password, MFA,
sessions. All calls go through the backend's service account, scoped to the
``sub`` of the caller's verified access token.

MFA *enrolment* can't be done over the Admin API (Keycloak only registers OTP
during a login flow). The app starts it with an application-initiated action
(``kc_action=CONFIGURE_TOTP`` / ``CONFIGURE_RECOVERY_AUTHN_CODES``) and then
re-reads ``GET /account/mfa/``.
"""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.keycloak_admin import KeycloakAdminError, epoch_ms_to_iso, get_admin
from accounts.models import ControlAuditLog, User

MFA_TYPES = {"otp": "otp", "recovery-authn-codes": "recovery_codes", "webauthn": "security_key"}


class IsKeycloakSession(permissions.BasePermission):
    message = "Sign in with your TRADΞOS ID to manage this account."

    def has_permission(self, request, view):
        return bool(
            settings.KEYCLOAK_ENABLED
            and request.user
            and request.user.is_authenticated
            and request.user.keycloak_sub
            # request.auth is the claims dict only for Keycloak-authenticated requests
            and isinstance(request.auth, dict)
        )


class AccountView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsKeycloakSession]

    def handle_exception(self, exc):
        if isinstance(exc, KeycloakAdminError):
            return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
        return super().handle_exception(exc)

    @property
    def sub(self) -> str:
        return self.request.user.keycloak_sub

    def audit(self, action: str, detail: dict | None = None) -> None:
        ControlAuditLog.objects.create(user=self.request.user, action=action, detail=detail or {})


class SensitiveAccountView(AccountView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "account_sensitive"

    def check_current_password(self, request, admin) -> Response | None:
        current = request.data.get("current_password") or ""
        if not current:
            return Response(
                {"detail": "Enter your current password.", "code": "password_required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        username = admin.get_user(self.sub).get("username") or request.user.email
        if not admin.verify_password(username, current):
            self.audit("account.password_check_failed")
            return Response(
                {"detail": "Current password is incorrect.", "code": "password_incorrect"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None


def _mfa_status(admin, sub: str) -> dict:
    types = admin.credential_types(sub)
    return {key: (kc in types) for kc, key in MFA_TYPES.items()}


class ProfileView(SensitiveAccountView):
    """GET profile; PATCH first_name/last_name (and email with current_password)."""

    def get_throttles(self):
        # Reading the profile isn't sensitive; only email changes are
        if self.request.method == "GET":
            return []
        return super().get_throttles()

    def get(self, request):
        admin = get_admin()
        kc = admin.get_user(self.sub)
        return Response(
            {
                "email": kc.get("email", request.user.email),
                "email_verified": bool(kc.get("emailVerified")),
                "first_name": kc.get("firstName", ""),
                "last_name": kc.get("lastName", ""),
                "created_at": epoch_ms_to_iso(kc.get("createdTimestamp")),
                "mfa": _mfa_status(admin, self.sub),
                "required_actions": kc.get("requiredActions", []),
                "live_trading_enabled": request.user.live_trading_enabled,
            }
        )

    def patch(self, request):
        admin = get_admin()
        changes: dict = {}
        for field, kc_field in (("first_name", "firstName"), ("last_name", "lastName")):
            if field in request.data:
                value = str(request.data[field]).strip()
                if len(value) > 100:
                    return Response({"detail": f"{field} is too long."}, status=400)
                changes[kc_field] = value

        new_email = (request.data.get("email") or "").strip().lower()
        if new_email and new_email != request.user.email.lower():
            denied = self.check_current_password(request, admin)
            if denied:
                return denied
            if User.objects.filter(email__iexact=new_email).exclude(pk=request.user.pk).exists():
                return Response({"detail": "That email can't be used."}, status=400)
            changes.update({"email": new_email, "emailVerified": False})

        if not changes:
            return Response({"detail": "Nothing to update."}, status=400)

        with transaction.atomic():
            admin.update_user(self.sub, changes)
            user = request.user
            fields = []
            if "email" in changes:
                user.email = new_email
                fields.append("email")
            if "firstName" in changes or "lastName" in changes:
                kc = admin.get_user(self.sub)
                user.full_name = " ".join(
                    p for p in (kc.get("firstName"), kc.get("lastName")) if p
                ).strip()
                fields.append("full_name")
            if fields:
                user.save(update_fields=fields)
        self.audit("account.profile_updated", {"fields": sorted(changes)})
        return self.get(request)


class PasswordView(SensitiveAccountView):
    def post(self, request):
        new = request.data.get("new_password") or ""
        if len(new) < 12:
            return Response(
                {"detail": "Use at least 12 characters.", "code": "password_too_short"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        admin = get_admin()
        denied = self.check_current_password(request, admin)
        if denied:
            return denied
        admin.set_password(self.sub, new)  # Keycloak enforces the realm password policy
        self.audit("account.password_changed")
        return Response({"detail": "Password changed."})


class MfaView(AccountView):
    def get(self, request):
        admin = get_admin()
        return Response(
            {
                **_mfa_status(admin, self.sub),
                # Actions the app passes as kc_action to start enrolment
                "enrol_actions": {
                    "otp": "CONFIGURE_TOTP",
                    "recovery_codes": "CONFIGURE_RECOVERY_AUTHN_CODES",
                },
            }
        )


class RemoveOtpView(SensitiveAccountView):
    def post(self, request):
        if request.user.live_trading_enabled:
            return Response(
                {
                    "detail": "Live trading requires two-factor authentication. "
                    "Turn live trading off first.",
                    "code": "live_requires_mfa",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        admin = get_admin()
        denied = self.check_current_password(request, admin)
        if denied:
            return denied
        removed = admin.delete_credentials_of_type(self.sub, "otp")
        # Recovery codes are only a backup for OTP; remove them with it
        removed_codes = admin.delete_credentials_of_type(self.sub, "recovery-authn-codes")
        request.user.totp_enabled = False
        request.user.save(update_fields=["totp_enabled"])
        self.audit("account.mfa_removed", {"otp": removed, "recovery_codes": removed_codes})
        return Response(_mfa_status(admin, self.sub))


class SessionsView(AccountView):
    def get(self, request):
        admin = get_admin()
        current = request.auth.get("sid")
        rows = [
            {
                "id": s.get("id"),
                "ip_address": s.get("ipAddress"),
                "started_at": epoch_ms_to_iso(s.get("start")),
                "last_access_at": epoch_ms_to_iso(s.get("lastAccess")),
                "clients": sorted((s.get("clients") or {}).values()),
                "current": s.get("id") == current,
            }
            for s in admin.sessions(self.sub)
        ]
        rows.sort(key=lambda r: r["last_access_at"] or "", reverse=True)
        return Response(rows)


class SessionDetailView(AccountView):
    def delete(self, request, session_id: str):
        admin = get_admin()
        # Only sessions that belong to the caller can be revoked
        if session_id not in {s.get("id") for s in admin.sessions(self.sub)}:
            return Response({"detail": "Session not found."}, status=404)
        admin.delete_session(session_id)
        self.audit("account.session_revoked", {"current": session_id == request.auth.get("sid")})
        return Response(status=status.HTTP_204_NO_CONTENT)


class LogoutAllView(AccountView):
    def post(self, request):
        get_admin().logout_all(self.sub)
        self.audit("account.logout_all")
        return Response({"detail": "Signed out on all devices."})
