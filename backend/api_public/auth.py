"""Authenticate with X-API-Key header for public API."""

from __future__ import annotations

from rest_framework import authentication, exceptions

from billing.api_keys import verify_api_key


class TradeosApiKeyAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        raw = request.headers.get("X-API-Key") or request.META.get("HTTP_X_API_KEY")
        if not raw:
            return None
        user = verify_api_key(raw)
        if user is None:
            raise exceptions.AuthenticationFailed("Invalid API key")
        if not user.is_active:
            raise exceptions.AuthenticationFailed("Inactive user")
        return (user, raw)
