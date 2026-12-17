"""
Keycloak (OIDC) token authentication.

Access tokens from the ``tradeos-app`` client are RS256 JWTs signed by the
realm. We verify them locally against the realm's JWKS (cached), then map the
token subject to a local ``User``:

1. ``User.keycloak_sub == sub``: already linked.
2. Otherwise a legacy user with the same **verified** email is linked once.
   Unverified emails are never linked, so nobody can claim an existing
   account by registering its address in Keycloak.
3. Otherwise a new local user is provisioned (wallet + subscription), exactly
   like ``RegisterView``.

Tokens with a different issuer are ignored (return ``None``) so the legacy
SimpleJWT authenticator can still handle them while both run side by side.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import jwt
from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework_simplejwt.authentication import JWTAuthentication

logger = logging.getLogger("accounts.keycloak")

_jwks_lock = threading.Lock()
_jwks_clients: dict[str, jwt.PyJWKClient] = {}


def issuer() -> str:
    return f"{settings.KEYCLOAK_PUBLIC_URL}/realms/{settings.KEYCLOAK_REALM}"


def internal_realm_url() -> str:
    return f"{settings.KEYCLOAK_SERVER_URL}/realms/{settings.KEYCLOAK_REALM}"


def _jwks_client() -> jwt.PyJWKClient:
    url = f"{internal_realm_url()}/protocol/openid-connect/certs"
    with _jwks_lock:
        client = _jwks_clients.get(url)
        if client is None:
            client = jwt.PyJWKClient(
                url,
                cache_keys=True,
                lifespan=300,
                timeout=int(settings.KEYCLOAK_TIMEOUT_SECONDS),
            )
            _jwks_clients[url] = client
        return client


def reset_jwks_cache() -> None:
    with _jwks_lock:
        _jwks_clients.clear()


def looks_like_keycloak_token(token: str) -> bool:
    """Cheap pre-check on the *unverified* issuer so legacy tokens pass through."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return False
    return claims.get("iss") == issuer()


def verify_token(token: str, signing_key: Any | None = None) -> dict[str, Any]:
    """Verify signature, issuer, audience and expiry; return the claims.

    ``signing_key`` lets tests pass a key directly instead of hitting JWKS.
    """
    try:
        key = signing_key or _jwks_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.KEYCLOAK_AUDIENCE,
            issuer=issuer(),
            leeway=30,
            options={"require": ["exp", "iat", "iss", "sub", "aud"]},
        )
    except jwt.PyJWKClientError as exc:
        logger.warning("Keycloak JWKS unavailable: %s", exc)
        raise exceptions.AuthenticationFailed(
            "Identity provider unavailable.", code="idp_unavailable"
        ) from exc
    except jwt.ExpiredSignatureError as exc:
        raise exceptions.AuthenticationFailed("Token expired.", code="token_expired") from exc
    except jwt.PyJWTError as exc:
        raise exceptions.AuthenticationFailed("Invalid token.", code="token_invalid") from exc
    # Only access tokens: reject ID / refresh tokens presented as bearer
    if claims.get("typ", "Bearer") != "Bearer":
        raise exceptions.AuthenticationFailed("Not an access token.", code="token_invalid")
    return claims


def _full_name(claims: dict[str, Any]) -> str:
    name = (claims.get("name") or "").strip()
    if name:
        return name
    return " ".join(
        p for p in (claims.get("given_name"), claims.get("family_name")) if p
    ).strip()


def resolve_user(claims: dict[str, Any]):
    """Return the local user for verified ``claims`` (link or provision)."""
    from accounts.models import ControlAuditLog, User

    sub = claims["sub"]
    user = User.objects.filter(keycloak_sub=sub).first()
    if user is not None:
        if not user.is_active:
            raise exceptions.AuthenticationFailed("Account disabled.", code="user_inactive")
        return user

    email = (claims.get("email") or "").strip().lower()
    if not email:
        raise exceptions.AuthenticationFailed(
            "Token has no email; add the 'email' scope.", code="email_missing"
        )

    existing = User.objects.filter(email__iexact=email).first()
    if existing is not None:
        if existing.keycloak_sub and existing.keycloak_sub != sub:
            raise exceptions.AuthenticationFailed(
                "This email is linked to a different identity.", code="identity_conflict"
            )
        if not claims.get("email_verified"):
            raise exceptions.PermissionDenied(
                "Verify your email in your TRADΞOS ID to link your existing account."
            )
        if not existing.is_active:
            raise exceptions.AuthenticationFailed("Account disabled.", code="user_inactive")
        existing.keycloak_sub = sub
        existing.save(update_fields=["keycloak_sub"])
        ControlAuditLog.objects.create(
            user=existing, action="auth.keycloak_linked", detail={"method": "verified_email"}
        )
        return existing

    from billing.models import get_or_create_subscription
    from wallet.services import ensure_cash_account

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=None,  # unusable: Keycloak owns the credential
                full_name=_full_name(claims),
                keycloak_sub=sub,
            )
            ensure_cash_account(user)
            get_or_create_subscription(user)
            ControlAuditLog.objects.create(
                user=user, action="auth.keycloak_provisioned", detail={}
            )
    except IntegrityError:
        # Two first requests raced; the other one created the user
        user = User.objects.get(keycloak_sub=sub)
    return user


class KeycloakAuthentication(BaseAuthentication):
    """DRF authenticator: ``request.user`` = local user, ``request.auth`` = claims."""

    keyword = b"bearer"

    def authenticate(self, request):
        if not settings.KEYCLOAK_ENABLED:
            return None
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() != self.keyword:
            return None
        token = parts[1].decode("latin-1")
        if not looks_like_keycloak_token(token):
            return None  # let the legacy authenticator try
        claims = verify_token(token)
        return resolve_user(claims), claims

    def authenticate_header(self, request):
        return 'Bearer realm="tradeos"'


class LegacyJWTAuthentication(JWTAuthentication):
    """SimpleJWT login tokens, accepted only while LEGACY_AUTH_ENABLED is on."""

    def authenticate(self, request):
        if not getattr(settings, "LEGACY_AUTH_ENABLED", True):
            return None
        result = super().authenticate(request)
        if result is None:
            return None
        from accounts.sessions import SID_CLAIM, is_revoked, touch

        sid = result[1].get(SID_CLAIM)
        if is_revoked(sid):
            raise exceptions.AuthenticationFailed("This device was signed out.", code="session_revoked")
        touch(sid, request)
        return result
