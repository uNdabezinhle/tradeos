"""
Thin Keycloak Admin REST client for in-app account management.

Authenticates as the ``tradeos-backend`` service account (client credentials;
realm-management roles view-users / query-users / manage-users). Every call is
scoped to one user id taken from a verified token, never from request input.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
from django.conf import settings
from django.core.cache import cache

_TOKEN_CACHE_KEY = "keycloak:admin-token"


class KeycloakAdminError(Exception):
    def __init__(self, message: str, status: int = 502, code: str = "idp_error"):
        super().__init__(message)
        self.status = status
        self.code = code


class KeycloakAdmin:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(timeout=settings.KEYCLOAK_TIMEOUT_SECONDS)
        base = settings.KEYCLOAK_SERVER_URL
        realm = settings.KEYCLOAK_REALM
        self.token_url = f"{base}/realms/{realm}/protocol/openid-connect/token"
        self.admin_url = f"{base}/admin/realms/{realm}"

    # ------------------------------------------------------------------ auth
    def _service_token(self) -> str:
        cached = cache.get(_TOKEN_CACHE_KEY)
        if cached:
            return cached
        if not settings.KEYCLOAK_ADMIN_CLIENT_SECRET:
            raise KeycloakAdminError(
                "KEYCLOAK_ADMIN_CLIENT_SECRET is not configured.", 503, "idp_not_configured"
            )
        try:
            resp = self._client.post(
                self.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": settings.KEYCLOAK_ADMIN_CLIENT_ID,
                    "client_secret": settings.KEYCLOAK_ADMIN_CLIENT_SECRET,
                },
            )
        except httpx.HTTPError as exc:
            raise KeycloakAdminError("Identity provider unreachable.", 503, "idp_unavailable") from exc
        if resp.status_code != 200:
            raise KeycloakAdminError("Identity provider rejected the service account.")
        data = resp.json()
        token = data["access_token"]
        ttl = max(10, int(data.get("expires_in", 60)) - 30)
        cache.set(_TOKEN_CACHE_KEY, token, ttl)
        return token

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self._service_token()}"}
            try:
                resp = self._client.request(method, f"{self.admin_url}{path}", headers=headers, **kw)
            except httpx.HTTPError as exc:
                raise KeycloakAdminError(
                    "Identity provider unreachable.", 503, "idp_unavailable"
                ) from exc
            if resp.status_code == 401 and attempt == 1:
                cache.delete(_TOKEN_CACHE_KEY)  # token revoked/rotated: retry once
                continue
            if resp.status_code == 404:
                raise KeycloakAdminError("Identity not found.", 404, "idp_user_not_found")
            if resp.status_code >= 400:
                detail = _error_text(resp)
                status = 400 if resp.status_code in (400, 409) else 502
                raise KeycloakAdminError(detail or "Identity provider error.", status)
            return resp
        raise KeycloakAdminError("Identity provider rejected the service account.")

    # ------------------------------------------------------------------ users
    def get_user(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", f"/users/{user_id}").json()

    def update_user(self, user_id: str, changes: dict[str, Any]) -> None:
        # PUT replaces the representation: merge onto the current one
        current = self.get_user(user_id)
        allowed = {k: current[k] for k in ("username", "email", "firstName", "lastName",
                                          "emailVerified", "enabled", "attributes")
                   if k in current}
        self._request("PUT", f"/users/{user_id}", json={**allowed, **changes})

    def delete_user(self, user_id: str) -> None:
        self._request("DELETE", f"/users/{user_id}")

    # ------------------------------------------------------------------ passwords
    def verify_password(self, username: str, password: str) -> bool:
        """Re-check the user's current password (direct grant on the backend client).

        Any session this creates is immediately logged out again.
        """
        try:
            resp = self._client.post(
                self.token_url,
                data={
                    "grant_type": "password",
                    "client_id": settings.KEYCLOAK_ADMIN_CLIENT_ID,
                    "client_secret": settings.KEYCLOAK_ADMIN_CLIENT_SECRET,
                    "username": username,
                    "password": password,
                    "scope": "openid",
                },
            )
        except httpx.HTTPError as exc:
            raise KeycloakAdminError("Identity provider unreachable.", 503, "idp_unavailable") from exc
        if resp.status_code != 200:
            # 401 = wrong password. 400 "Account is not fully set up" = correct
            # password but a pending required action (e.g. CONFIGURE_TOTP).
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            return resp.status_code == 400 and "not fully set up" in str(body.get("error_description", ""))
        refresh = resp.json().get("refresh_token")
        if refresh:
            try:
                self._client.post(
                    self.token_url.replace("/token", "/logout"),
                    data={
                        "client_id": settings.KEYCLOAK_ADMIN_CLIENT_ID,
                        "client_secret": settings.KEYCLOAK_ADMIN_CLIENT_SECRET,
                        "refresh_token": refresh,
                    },
                )
            except httpx.HTTPError:
                pass
        return True

    def set_password(self, user_id: str, new_password: str) -> None:
        self._request(
            "PUT",
            f"/users/{user_id}/reset-password",
            json={"type": "password", "value": new_password, "temporary": False},
        )

    # ------------------------------------------------------------------ MFA
    def credentials(self, user_id: str) -> list[dict[str, Any]]:
        return self._request("GET", f"/users/{user_id}/credentials").json()

    def credential_types(self, user_id: str) -> set[str]:
        return {c.get("type", "") for c in self.credentials(user_id)}

    def has_otp(self, user_id: str) -> bool:
        return "otp" in self.credential_types(user_id)

    def delete_credentials_of_type(self, user_id: str, cred_type: str) -> int:
        removed = 0
        for cred in self.credentials(user_id):
            if cred.get("type") == cred_type:
                self._request("DELETE", f"/users/{user_id}/credentials/{cred['id']}")
                removed += 1
        return removed

    # ------------------------------------------------------------------ sessions
    def sessions(self, user_id: str) -> list[dict[str, Any]]:
        return self._request("GET", f"/users/{user_id}/sessions").json()

    def delete_session(self, session_id: str) -> None:
        self._request("DELETE", f"/sessions/{session_id}")

    def logout_all(self, user_id: str) -> None:
        self._request("POST", f"/users/{user_id}/logout")


def _error_text(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return ""
    if isinstance(data, dict):
        return str(data.get("errorMessage") or data.get("error_description") or data.get("error") or "")
    return ""


def get_admin() -> KeycloakAdmin:
    return KeycloakAdmin()


def epoch_ms_to_iso(ms: int | None) -> str | None:
    if not ms:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))
