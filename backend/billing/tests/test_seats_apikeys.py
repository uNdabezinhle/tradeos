"""Desk seats and API keys."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from billing.api_keys import create_api_key, verify_api_key
from billing.models import get_or_create_subscription
from billing.seats import SeatError, invite_seat, seat_count

User = get_user_model()


@pytest.mark.django_db
def test_desk_invite_and_limit():
    owner = User.objects.create_user(email="desk@example.co.za", password="SecurePass1234!")
    sub = get_or_create_subscription(owner)
    sub.tier = "desk"
    sub.save()
    for i in range(4):
        User.objects.create_user(
            email=f"m{i}@example.co.za", password="SecurePass1234!"
        )
        invite_seat(owner, f"m{i}@example.co.za")
    # owner + 4 invites = 5 slots (pending count toward limit)
    User.objects.create_user(email="overflow@example.co.za", password="SecurePass1234!")
    with pytest.raises(SeatError):
        invite_seat(owner, "overflow@example.co.za")
    from billing.models import DeskMembership
    from billing.seats import accept_seat

    for m in DeskMembership.objects.filter(owner=owner):
        accept_seat(m.member, m.id)
    assert seat_count(owner) == 5


@pytest.mark.django_db
def test_api_key_create_and_public_api():
    user = User.objects.create_user(email="api@example.co.za", password="SecurePass1234!")
    sub = get_or_create_subscription(user)
    sub.tier = "pro"
    sub.save()
    row, raw = create_api_key(user, name="ci")
    assert raw.startswith("tos_")
    assert verify_api_key(raw).id == user.id
    assert verify_api_key("tos_invalid") is None

    client = APIClient()
    resp = client.get("/api/v1/public/bots/", HTTP_X_API_KEY=raw)
    assert resp.status_code == 200
    assert resp.data == []
