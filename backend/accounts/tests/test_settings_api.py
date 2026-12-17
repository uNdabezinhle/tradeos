"""Settings API: devices, login history, preferences, live checklist, API key actions."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.crypto import decrypt_credentials, encrypt_credentials
from accounts.models import AuthSession, LoginEvent, VenueCredential
from accounts.sessions import device_label

User = get_user_model()
PW = "SecurePass1234!"
CHROME_WIN = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
SAFARI_IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
                 "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


def login(email, ua=CHROME_WIN):
    c = APIClient(HTTP_USER_AGENT=ua)
    r = c.post("/api/v1/auth/login/", {"email": email, "password": PW}, format="json")
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    return c, r.data


def test_device_label():
    assert device_label(CHROME_WIN) == "Chrome on Windows"
    assert device_label(SAFARI_IPHONE) == "Safari on iPhone"
    assert device_label("Dart/3.3 (dart:io)") == "TRADΞOS app"
    assert device_label("") == "Unknown device"


# ------------------------------------------------------------------ devices
@pytest.mark.django_db
def test_devices_list_and_sign_out_one():
    User.objects.create_user(email="dev@example.co.za", password=PW)
    laptop, _ = login("dev@example.co.za")
    phone, phone_tokens = login("dev@example.co.za", SAFARI_IPHONE)

    rows = laptop.get("/api/v1/auth/devices/").data["sessions"]
    assert len(rows) == 2 and rows[0]["current"] is True
    assert rows[0]["device"] == "Chrome on Windows"
    phone_row = next(r for r in rows if not r["current"])
    assert phone_row["device"] == "Safari on iPhone"

    assert laptop.delete(f"/api/v1/auth/devices/{phone_row['id']}/").status_code == 204
    # The phone's access token and refresh token both stop working
    assert phone.get("/api/v1/auth/me/").status_code == 401
    r = APIClient().post("/api/v1/auth/refresh/", {"refresh": phone_tokens["refresh"]},
                         format="json")
    assert r.status_code == 401
    # The laptop is unaffected
    assert laptop.get("/api/v1/auth/me/").status_code == 200
    assert len(laptop.get("/api/v1/auth/devices/").data["sessions"]) == 1


@pytest.mark.django_db
def test_sign_out_others_and_logout():
    User.objects.create_user(email="dev2@example.co.za", password=PW)
    a, _ = login("dev2@example.co.za")
    b, _ = login("dev2@example.co.za", SAFARI_IPHONE)
    c, _ = login("dev2@example.co.za", SAFARI_IPHONE)
    assert a.post("/api/v1/auth/devices/sign-out-others/").data["signed_out"] == 2
    assert b.get("/api/v1/auth/me/").status_code == 401
    assert c.get("/api/v1/auth/me/").status_code == 401
    assert a.post("/api/v1/auth/logout/").status_code == 204
    assert a.get("/api/v1/auth/me/").status_code == 401


@pytest.mark.django_db
def test_cannot_sign_out_someone_elses_device():
    User.objects.create_user(email="u1@example.co.za", password=PW)
    User.objects.create_user(email="u2@example.co.za", password=PW)
    a, _ = login("u1@example.co.za")
    login("u2@example.co.za")
    other = AuthSession.objects.get(user__email="u2@example.co.za")
    assert a.delete(f"/api/v1/auth/devices/{other.id}/").status_code == 404
    assert AuthSession.objects.get(id=other.id).revoked_at is None


@pytest.mark.django_db
def test_refresh_keeps_session_and_device():
    User.objects.create_user(email="ref@example.co.za", password=PW)
    _, tokens = login("ref@example.co.za")
    r = APIClient().post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
    assert r.status_code == 200
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    rows = c.get("/api/v1/auth/devices/").data["sessions"]
    assert len(rows) == 1 and rows[0]["current"] is True


# ------------------------------------------------------------ login history
@pytest.mark.django_db
def test_login_history_records_success_and_failure():
    User.objects.create_user(email="hist@example.co.za", password=PW)
    bad = APIClient().post("/api/v1/auth/login/",
                           {"email": "hist@example.co.za", "password": "wrong-password!"},
                           format="json")
    assert bad.status_code == 400
    c, _ = login("hist@example.co.za")
    rows = c.get("/api/v1/auth/login-history/").data
    assert [r["success"] for r in rows] == [True, False]
    assert rows[0]["device"] == "Chrome on Windows"
    # Unknown emails are not recorded (no user to attach them to)
    APIClient().post("/api/v1/auth/login/", {"email": "nobody@example.co.za", "password": "x" * 12},
                     format="json")
    assert LoginEvent.objects.filter(user__isnull=True).count() == 0


# --------------------------------------------------------------- preferences
@pytest.mark.django_db
def test_preferences_defaults_and_update():
    User.objects.create_user(email="pref@example.co.za", password=PW)
    c, _ = login("pref@example.co.za")
    d = c.get("/api/v1/auth/preferences/").data
    assert d["display_currency"] == "USDT" and d["timezone"] == "Africa/Johannesburg"
    assert d["default_venue"] == "paper" and d["default_interval"] == "1h"
    assert d["usdtzar"] is None  # no premium samples yet
    assert d["decimals"] == 4
    r = c.patch("/api/v1/auth/preferences/", {
        "display_currency": "ZAR", "default_interval": "15m",
        "default_allocation": "2500", "default_stop_loss_pct": "3",
        "theme": "light", "compact_numbers": True, "decimals": 8,
    }, format="json")
    assert r.status_code == 200, r.data
    assert r.data["display_currency"] == "ZAR" and Decimal(r.data["default_allocation"]) == 2500


@pytest.mark.django_db
@pytest.mark.parametrize("field,value", [
    ("timezone", "Mars/Olympus"), ("default_venue", "nasdaq"), ("default_interval", "7m"),
    ("default_allocation", "0"), ("default_stop_loss_pct", "80"), ("display_currency", "EUR"),
    ("decimals", 3),
])
def test_preferences_validation(field, value):
    User.objects.create_user(email=f"pv-{field}@example.co.za", password=PW)
    c, _ = login(f"pv-{field}@example.co.za")
    assert c.patch("/api/v1/auth/preferences/", {field: value}, format="json").status_code == 400


# ----------------------------------------------------------- live checklist
@pytest.mark.django_db
def test_live_status_checklist(settings):
    settings.LIVE_TRADING_ENABLED = False
    settings.LEGAL_LIVE_APPROVED = False
    user = User.objects.create_user(email="live@example.co.za", password=PW)
    c, _ = login("live@example.co.za")
    d = c.get("/api/v1/auth/live/status/").data
    assert d["ready"] is False and d["can_acknowledge"] is False
    done = {i["key"]: i["done"] for i in d["items"]}
    assert done == {"platform": False, "legal": False, "two_factor": False,
                    "trade_key": False, "acknowledged": False}
    user.totp_enabled = True
    user.save()
    VenueCredential.objects.create(user=user, venue="binance", label="main",
                                   ciphertext=encrypt_credentials("k" * 20, "s" * 20))
    d = c.get("/api/v1/auth/live/status/").data
    done = {i["key"]: i["done"] for i in d["items"]}
    assert done["two_factor"] and done["trade_key"] and d["can_acknowledge"] is True


# ---------------------------------------------------------------- API keys
def _cred(user, **kw):
    return VenueCredential.objects.create(
        user=user, venue=kw.get("venue", "binance"), label=kw.get("label", "main"),
        ciphertext=encrypt_credentials("AAAAoldkey1234", "oldsecret"), key_hint="1234",
    )


@pytest.mark.django_db
def test_replace_rename_and_delete_key():
    user = User.objects.create_user(email="keys@example.co.za", password=PW)
    c, _ = login("keys@example.co.za")
    cred = _cred(user)
    cred.last_test_ok = True
    cred.can_withdraw = True
    cred.save()
    r = c.patch(f"/api/v1/auth/credentials/{cred.id}/",
                {"label": "trading", "api_key": "BBBBnewkey9876", "api_secret": "newsecret"},
                format="json")
    assert r.status_code == 200, r.data
    assert r.data["label"] == "trading" and r.data["key_hint"] == "9876"
    assert r.data["can_withdraw"] is None and r.data["last_test_ok"] is None
    cred.refresh_from_db()
    assert decrypt_credentials(bytes(cred.ciphertext))["api_secret"] == "newsecret"
    assert "api_secret" not in r.data
    # Both halves needed to replace
    assert c.patch(f"/api/v1/auth/credentials/{cred.id}/", {"api_key": "x" * 10},
                   format="json").status_code == 400
    assert c.delete(f"/api/v1/auth/credentials/{cred.id}/").status_code == 204
    assert not VenueCredential.objects.filter(id=cred.id).exists()


@pytest.mark.django_db
def test_cannot_touch_someone_elses_key():
    owner = User.objects.create_user(email="owner@example.co.za", password=PW)
    User.objects.create_user(email="other@example.co.za", password=PW)
    cred = _cred(owner)
    c, _ = login("other@example.co.za")
    assert c.delete(f"/api/v1/auth/credentials/{cred.id}/").status_code == 404
    assert c.post(f"/api/v1/auth/credentials/{cred.id}/test/").status_code == 404
    assert c.patch(f"/api/v1/auth/credentials/{cred.id}/", {"label": "x"},
                   format="json").status_code == 404


@pytest.mark.django_db
def test_key_test_warns_on_withdrawal_rights(monkeypatch):
    from accounts import key_check

    async def fake_check(venue, secrets):
        assert secrets["api_key"] == "AAAAoldkey1234"
        return {"ok": True, "detail": "Connected.", "can_trade": True, "can_withdraw": True}

    monkeypatch.setattr(key_check, "check_key", fake_check)
    user = User.objects.create_user(email="kt@example.co.za", password=PW)
    cred = _cred(user)
    c, _ = login("kt@example.co.za")
    r = c.post(f"/api/v1/auth/credentials/{cred.id}/test/")
    assert r.status_code == 200 and r.data["ok"] is True
    assert any("withdraw" in w for w in r.data["warnings"])
    cred.refresh_from_db()
    assert cred.last_test_ok is True and cred.can_withdraw is True
    listed = c.get("/api/v1/auth/credentials/").data
    rows = listed["results"] if isinstance(listed, dict) else listed
    assert rows[0]["can_withdraw"] is True


@pytest.mark.django_db
def test_binance_key_check_reads_permissions(monkeypatch):
    import asyncio

    from accounts.key_check import check_key
    from brokers.binance_live import BinanceLiveAdapter

    async def fake_signed(self, method, path, params=None):
        assert method == "GET" and path == "/api/v3/account"
        return {"canTrade": True, "canWithdraw": False,
                "balances": [{"asset": "USDT", "free": "10", "locked": "0"},
                             {"asset": "BTC", "free": "0", "locked": "0"}]}

    monkeypatch.setattr(BinanceLiveAdapter, "_signed_request", fake_signed)
    out = asyncio.run(check_key("binance", {"api_key": "k" * 20, "api_secret": "s" * 20}))
    assert out["ok"] is True and out["can_trade"] is True and out["can_withdraw"] is False
    assert "1 asset" in out["detail"]
