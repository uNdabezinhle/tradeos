"""Keycloak auth: token verification, user linking/provisioning, account API."""

from __future__ import annotations

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts import keycloak
from accounts.keycloak_admin import KeycloakAdminError
from accounts.models import ControlAuditLog

User = get_user_model()

PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISSUER = "http://kc.test/realms/tradeos"


@pytest.fixture(autouse=True)
def _clear_throttles():
    # Anonymous/login throttles live in the shared cache; don't leak counts
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def kc_settings(settings, monkeypatch):
    settings.KEYCLOAK_ENABLED = True
    settings.LEGACY_AUTH_ENABLED = True
    settings.KEYCLOAK_PUBLIC_URL = "http://kc.test"
    settings.KEYCLOAK_SERVER_URL = "http://keycloak:8080"
    settings.KEYCLOAK_REALM = "tradeos"
    settings.KEYCLOAK_AUDIENCE = "tradeos-api"
    fake_jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda token: SimpleNamespace(key=PRIVATE.public_key())
    )
    monkeypatch.setattr(keycloak, "_jwks_client", lambda: fake_jwks)
    return settings


def make_token(key=PRIVATE, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": ["tradeos-api", "account"],
        "sub": "kc-sub-1",
        "typ": "Bearer",
        "azp": "tradeos-app",
        "sid": "session-1",
        "iat": now,
        "exp": now + 300,
        "email": "trader@example.co.za",
        "email_verified": True,
        "name": "Thandi Trader",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


def api(token: str | None = None) -> APIClient:
    c = APIClient()
    if token:
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return c


# ------------------------------------------------------------------ auth + provisioning
@pytest.mark.django_db
def test_new_identity_is_provisioned_with_wallet():
    resp = api(make_token()).get("/api/v1/auth/me/")
    assert resp.status_code == 200, resp.data
    assert resp.data["email"] == "trader@example.co.za"
    assert resp.data["auth_provider"] == "keycloak"
    user = User.objects.get(keycloak_sub="kc-sub-1")
    assert user.full_name == "Thandi Trader"
    assert not user.has_usable_password()
    assert ControlAuditLog.objects.filter(user=user, action="auth.keycloak_provisioned").exists()
    # Second request reuses the same user
    assert api(make_token()).get("/api/v1/auth/me/").status_code == 200
    assert User.objects.filter(email="trader@example.co.za").count() == 1


@pytest.mark.django_db
def test_existing_user_linked_by_verified_email():
    legacy = User.objects.create_user(email="trader@example.co.za", password="SecurePass1234!")
    resp = api(make_token()).get("/api/v1/auth/me/")
    assert resp.status_code == 200
    legacy.refresh_from_db()
    assert legacy.keycloak_sub == "kc-sub-1"
    assert ControlAuditLog.objects.filter(user=legacy, action="auth.keycloak_linked").exists()


@pytest.mark.django_db
def test_unverified_email_never_links_existing_account():
    legacy = User.objects.create_user(email="trader@example.co.za", password="SecurePass1234!")
    resp = api(make_token(email_verified=False)).get("/api/v1/auth/me/")
    assert resp.status_code == 403
    legacy.refresh_from_db()
    assert legacy.keycloak_sub is None


@pytest.mark.django_db
def test_email_linked_to_other_identity_is_rejected():
    User.objects.create_user(email="trader@example.co.za", password="x" * 12, keycloak_sub="other")
    assert api(make_token()).get("/api/v1/auth/me/").status_code == 401


@pytest.mark.django_db
def test_inactive_user_rejected():
    User.objects.create_user(email="a@b.co", password=None, keycloak_sub="kc-sub-1", is_active=False)
    assert api(make_token()).get("/api/v1/auth/me/").status_code == 401


@pytest.mark.django_db
@pytest.mark.parametrize(
    "token",
    [
        lambda: make_token(key=OTHER),  # wrong signature
        lambda: make_token(exp=int(time.time()) - 120),  # expired beyond leeway
        lambda: make_token(aud="account"),  # not for this API
        lambda: make_token(typ="ID"),  # ID token presented as bearer
        lambda: make_token(sub=None),  # missing subject
        lambda: make_token(email=None),  # no email scope
    ],
)
def test_bad_tokens_rejected(token):
    assert api(token()).get("/api/v1/auth/me/").status_code == 401


@pytest.mark.django_db
def test_foreign_issuer_falls_through_to_legacy_and_fails():
    # Not our issuer: Keycloak auth ignores it, SimpleJWT can't parse it -> 401
    assert api(make_token(iss="http://evil/realms/tradeos")).get("/api/v1/auth/me/").status_code == 401


@pytest.mark.django_db
def test_disabled_keycloak_ignores_tokens(settings):
    settings.KEYCLOAK_ENABLED = False
    assert api(make_token()).get("/api/v1/auth/me/").status_code == 401
    assert not User.objects.filter(keycloak_sub="kc-sub-1").exists()


@pytest.mark.django_db
def test_jwks_outage_is_401_not_500(monkeypatch):
    def boom():
        raise jwt.PyJWKClientError("down")

    monkeypatch.setattr(
        keycloak, "_jwks_client", lambda: SimpleNamespace(get_signing_key_from_jwt=lambda t: boom())
    )
    assert api(make_token()).get("/api/v1/auth/me/").status_code == 401


# ------------------------------------------------------------------ legacy coexistence
@pytest.mark.django_db
def test_legacy_login_still_works_side_by_side():
    User.objects.create_user(email="old@example.co.za", password="SecurePass1234!")
    login = api().post(
        "/api/v1/auth/login/",
        {"email": "old@example.co.za", "password": "SecurePass1234!"},
        format="json",
    )
    assert login.status_code == 200
    assert api(login.data["access"]).get("/api/v1/auth/me/").status_code == 200


@pytest.mark.django_db
def test_legacy_switched_off(settings):
    User.objects.create_user(email="old@example.co.za", password="SecurePass1234!")
    from rest_framework_simplejwt.tokens import RefreshToken

    old_access = str(RefreshToken.for_user(User.objects.get(email="old@example.co.za")).access_token)
    settings.LEGACY_AUTH_ENABLED = False
    for path in ("/api/v1/auth/login/", "/api/v1/auth/register/", "/api/v1/auth/refresh/"):
        resp = api().post(path, {}, format="json")
        assert resp.status_code == 410, path
        assert resp.data["code"] == "use_keycloak"
    assert api(old_access).get("/api/v1/auth/me/").status_code == 401
    assert api(make_token()).get("/api/v1/auth/me/").status_code == 200


@pytest.mark.django_db
def test_auth_config_endpoint(settings):
    resp = api().get("/api/v1/auth/config/")
    assert resp.status_code == 200
    assert resp.data["keycloak"] == {
        "enabled": True,
        "issuer": ISSUER,
        "realm": "tradeos",
        "client_id": "tradeos-app",
        "scopes": ["openid", "profile", "email"],
    }
    settings.KEYCLOAK_ENABLED = False
    assert api().get("/api/v1/auth/config/").data["keycloak"] == {"enabled": False}


# ------------------------------------------------------------------ account API
class FakeAdmin:
    def __init__(self):
        self.user = {
            "username": "trader@example.co.za",
            "email": "trader@example.co.za",
            "emailVerified": True,
            "firstName": "Thandi",
            "lastName": "Trader",
            "createdTimestamp": 1_700_000_000_000,
            "requiredActions": [],
        }
        self.creds = [{"id": "c1", "type": "password"}]
        self.sessions_ = [
            {"id": "session-1", "ipAddress": "1.2.3.4", "start": 1_700_000_000_000, "lastAccess": 1_700_000_100_000,
             "clients": {"x": "tradeos-app"}},
            {"id": "session-2", "ipAddress": "5.6.7.8", "start": 1_700_000_000_000, "lastAccess": 1_700_000_200_000, "clients": {}},
        ]
        self.password = "CorrectHorse123!"
        self.calls = []

    def get_user(self, uid):
        return dict(self.user)

    def update_user(self, uid, changes):
        self.calls.append(("update", changes))
        self.user.update(changes)

    def delete_user(self, uid):
        self.calls.append(("delete_user", uid))

    def verify_password(self, username, password):
        return password == self.password

    def set_password(self, uid, new):
        self.calls.append(("set_password", new))
        self.password = new

    def credential_types(self, uid):
        return {c["type"] for c in self.creds}

    def has_otp(self, uid):
        return "otp" in self.credential_types(uid)

    def delete_credentials_of_type(self, uid, t):
        before = len(self.creds)
        self.creds = [c for c in self.creds if c["type"] != t]
        return before - len(self.creds)

    def sessions(self, uid):
        return list(self.sessions_)

    def delete_session(self, sid):
        self.calls.append(("delete_session", sid))

    def logout_all(self, uid):
        self.calls.append(("logout_all", uid))


@pytest.fixture
def fake_admin(monkeypatch):
    admin = FakeAdmin()
    for mod in ("accounts.account_views", "accounts.keycloak_admin"):
        monkeypatch.setattr(f"{mod}.get_admin", lambda: admin)
    return admin


@pytest.fixture
def kc_client(db):
    c = api(make_token())
    assert c.get("/api/v1/auth/me/").status_code == 200  # provisions the user
    return c


@pytest.mark.django_db
def test_profile_get_and_update_names(kc_client, fake_admin):
    r = kc_client.get("/api/v1/account/profile/")
    assert r.status_code == 200
    assert r.data["first_name"] == "Thandi"
    assert r.data["mfa"] == {"otp": False, "recovery_codes": False, "security_key": False}
    r = kc_client.patch("/api/v1/account/profile/", {"last_name": "Mokoena"}, format="json")
    assert r.status_code == 200
    assert User.objects.get(keycloak_sub="kc-sub-1").full_name == "Thandi Mokoena"


@pytest.mark.django_db
def test_email_change_needs_current_password(kc_client, fake_admin):
    r = kc_client.patch("/api/v1/account/profile/", {"email": "new@example.co.za"}, format="json")
    assert r.status_code == 400 and r.data["code"] == "password_required"
    r = kc_client.patch(
        "/api/v1/account/profile/",
        {"email": "new@example.co.za", "current_password": "CorrectHorse123!"},
        format="json",
    )
    assert r.status_code == 200
    assert ("update", {"email": "new@example.co.za", "emailVerified": False}) in fake_admin.calls
    assert User.objects.get(keycloak_sub="kc-sub-1").email == "new@example.co.za"


@pytest.mark.django_db
def test_password_change(kc_client, fake_admin):
    bad = kc_client.post(
        "/api/v1/account/password/",
        {"current_password": "nope", "new_password": "AnotherGood123!"},
        format="json",
    )
    assert bad.status_code == 400 and bad.data["code"] == "password_incorrect"
    short = kc_client.post(
        "/api/v1/account/password/",
        {"current_password": "CorrectHorse123!", "new_password": "short"},
        format="json",
    )
    assert short.status_code == 400
    ok = kc_client.post(
        "/api/v1/account/password/",
        {"current_password": "CorrectHorse123!", "new_password": "AnotherGood123!"},
        format="json",
    )
    assert ok.status_code == 200
    assert ("set_password", "AnotherGood123!") in fake_admin.calls


@pytest.mark.django_db
def test_mfa_status_and_removal(kc_client, fake_admin):
    fake_admin.creds += [{"id": "o1", "type": "otp"}, {"id": "r1", "type": "recovery-authn-codes"}]
    r = kc_client.get("/api/v1/account/mfa/")
    assert r.data["otp"] is True and r.data["recovery_codes"] is True
    assert r.data["enrol_actions"]["otp"] == "CONFIGURE_TOTP"
    r = kc_client.post(
        "/api/v1/account/mfa/otp/remove/", {"current_password": "CorrectHorse123!"}, format="json"
    )
    assert r.status_code == 200
    assert r.data["otp"] is False and r.data["recovery_codes"] is False


@pytest.mark.django_db
def test_mfa_removal_blocked_while_live(kc_client, fake_admin):
    User.objects.filter(keycloak_sub="kc-sub-1").update(live_trading_enabled=True)
    r = kc_client.post(
        "/api/v1/account/mfa/otp/remove/", {"current_password": "CorrectHorse123!"}, format="json"
    )
    assert r.status_code == 400 and r.data["code"] == "live_requires_mfa"


@pytest.mark.django_db
def test_sessions_list_and_revoke(kc_client, fake_admin):
    r = kc_client.get("/api/v1/account/sessions/")
    assert [s["current"] for s in r.data] == [False, True]  # newest first; session-1 is ours
    assert kc_client.delete("/api/v1/account/sessions/not-mine/").status_code == 404
    assert kc_client.delete("/api/v1/account/sessions/session-2/").status_code == 204
    assert ("delete_session", "session-2") in fake_admin.calls
    assert kc_client.post("/api/v1/account/sessions/logout-all/").status_code == 200
    assert ("logout_all", "kc-sub-1") in fake_admin.calls


@pytest.mark.django_db
def test_account_api_requires_keycloak_session(fake_admin):
    from rest_framework_simplejwt.tokens import RefreshToken

    old = User.objects.create_user(email="old@example.co.za", password="SecurePass1234!")
    r = api(str(RefreshToken.for_user(old).access_token)).get("/api/v1/account/profile/")
    assert r.status_code == 403


@pytest.mark.django_db
def test_idp_errors_are_mapped(kc_client, monkeypatch):
    class Down(FakeAdmin):
        def get_user(self, uid):
            raise KeycloakAdminError("Identity provider unreachable.", 503, "idp_unavailable")

    monkeypatch.setattr("accounts.account_views.get_admin", lambda: Down())
    r = kc_client.get("/api/v1/account/profile/")
    assert r.status_code == 503 and r.data["code"] == "idp_unavailable"


@pytest.mark.django_db
def test_live_gate_uses_keycloak_otp(kc_client, fake_admin, settings):
    r = kc_client.post("/api/v1/auth/live/enable/", {"acknowledge_live_risk": True}, format="json")
    assert r.status_code == 400 and r.data["code"] == "totp_required"
    fake_admin.creds.append({"id": "o1", "type": "otp"})
    r = kc_client.post("/api/v1/auth/live/enable/", {"acknowledge_live_risk": True}, format="json")
    # MFA now satisfied; the platform gate (LIVE_TRADING_ENABLED=False) still says no
    assert r.data["code"] == "platform_live_disabled"
    assert User.objects.get(keycloak_sub="kc-sub-1").totp_enabled is True


@pytest.mark.django_db
def test_account_deletion_removes_identity_first(kc_client, fake_admin):
    r = kc_client.post("/api/v1/auth/me/delete/", {"confirm": True}, format="json")
    assert r.status_code == 200
    assert ("delete_user", "kc-sub-1") in fake_admin.calls
    assert not User.objects.filter(keycloak_sub="kc-sub-1").exists()


@pytest.mark.django_db
def test_account_deletion_aborts_if_idp_fails(kc_client, monkeypatch):
    class Down(FakeAdmin):
        def delete_user(self, uid):
            raise KeycloakAdminError("boom", 502)

    monkeypatch.setattr("accounts.keycloak_admin.get_admin", lambda: Down())
    r = kc_client.post("/api/v1/auth/me/delete/", {"confirm": True}, format="json")
    assert r.status_code == 502
    assert User.objects.get(keycloak_sub="kc-sub-1").is_active
