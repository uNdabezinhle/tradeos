"""TOTP recovery codes + POPIA export/delete."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.totp_recovery import generate_recovery_codes, hash_codes, verify_and_consume

User = get_user_model()


@pytest.mark.django_db
def test_recovery_code_single_use():
    user = User.objects.create_user(email="rec@example.co.za", password="SecurePass1234!")
    codes = generate_recovery_codes(2)
    user.totp_recovery_hashes = hash_codes(codes)
    user.save()
    assert verify_and_consume(user, codes[0]) is True
    assert verify_and_consume(user, codes[0]) is False
    assert verify_and_consume(user, codes[1]) is True


@pytest.mark.django_db
def test_popia_export_and_delete():
    user = User.objects.create_user(email="popia@example.co.za", password="SecurePass1234!")
    client = APIClient()
    client.force_authenticate(user=user)
    exp = client.get("/api/v1/auth/me/export/")
    assert exp.status_code == 200
    assert "user" in exp.data
    bad = client.post("/api/v1/auth/me/delete/", {}, format="json")
    assert bad.status_code == 400
    ok = client.post("/api/v1/auth/me/delete/", {"confirm": True}, format="json")
    assert ok.status_code == 200
    user.refresh_from_db()
    assert user.is_active is False
