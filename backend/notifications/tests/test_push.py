"""Push notifications via FCM HTTP v1."""

from __future__ import annotations

import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from notifications import push
from notifications.models import Kind, PushDevice
from notifications.services import deliver_now, notify

User = get_user_model()


@pytest.fixture
def sa(settings):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    settings.FCM_SERVICE_ACCOUNT_JSON = json.dumps({
        "project_id": "tradeos-test", "client_email": "fcm@tradeos-test.iam.gserviceaccount.com",
        "private_key": pem, "token_uri": "https://oauth2.googleapis.com/token"})
    cache.delete(push.TOKEN_CACHE)
    yield
    cache.delete(push.TOKEN_CACHE)


class Resp:
    def __init__(self, code, body):
        self.status_code, self._body = code, body
        self.text = json.dumps(body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture
def alice(db):
    return User.objects.create_user(email="push@example.co.za", password="SecurePass1234!")


def test_register_device(alice):
    c = APIClient()
    c.force_authenticate(alice)
    r = c.post("/api/v1/notifications/push/devices/", {"token": "tok1", "platform": "android"},
               format="json")
    assert r.status_code == 201 and r.data["server_configured"] is False
    bob = User.objects.create_user(email="b@example.co.za", password="SecurePass1234!")
    b = APIClient()
    b.force_authenticate(bob)
    b.post("/api/v1/notifications/push/devices/", {"token": "tok1", "platform": "android"},
           format="json")
    assert PushDevice.objects.get(token="tok1").user == bob  # token moved to the new account
    assert c.post("/api/v1/notifications/push/devices/", {"token": "x", "platform": "fax"},
                  format="json").status_code == 400
    for i in range(12):
        c.post("/api/v1/notifications/push/devices/", {"token": f"t{i}", "platform": "web"},
               format="json")
    assert alice.push_devices.count() == 10
    assert c.delete("/api/v1/notifications/push/devices/", {"token": "t11"},
                    format="json").status_code == 204
    prefs = c.get("/api/v1/notifications/preferences/").data
    assert prefs["push_devices"] == 9 and prefs["effective"]["push"]["fill"] is False


def test_send_mints_token_and_drops_dead_devices(alice, sa, monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(url)
        if "oauth2" in url:
            assert kw["data"]["grant_type"].endswith("jwt-bearer")
            return Resp(200, {"access_token": "ya29.x", "expires_in": 3600})
        if kw["json"]["message"]["token"] == "dead":
            return Resp(404, {"error": {"status": "NOT_FOUND", "details": ["UNREGISTERED"]}})
        assert kw["headers"]["Authorization"] == "Bearer ya29.x"
        assert kw["json"]["message"]["data"]["kind"] == "bot_error"
        return Resp(200, {"name": "projects/x/messages/1"})

    monkeypatch.setattr(push.httpx, "post", fake_post)
    PushDevice.objects.create(user=alice, token="good", platform="android")
    PushDevice.objects.create(user=alice, token="dead", platform="ios")
    n = notify(alice, Kind.BOT_ERROR, "Bot stopped", "boom")
    assert deliver_now(str(n.id))["push"] == "sent to 1/2"
    assert not PushDevice.objects.filter(token="dead").exists()
    assert sum("oauth2" in u for u in calls) == 1
    deliver_now(str(notify(alice, Kind.BOT_ERROR, "Again", "boom").id))
    assert sum("oauth2" in u for u in calls) == 1  # access token cached


def test_unconfigured_or_opted_out(alice):
    PushDevice.objects.create(user=alice, token="good", platform="android")
    n = notify(alice, Kind.BOT_ERROR, "x")
    assert deliver_now(str(n.id))["push"].startswith("skipped")
    from notifications.services import prefs_for
    p = prefs_for(alice)
    p.push_enabled = False
    p.save()
    n2 = notify(alice, Kind.BOT_ERROR, "y")
    assert "push" not in deliver_now(str(n2.id))
