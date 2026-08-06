"""Desk multi-seat invitations and limits."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from billing.enforcement import user_tier
from billing.models import DeskMembership, effective_tier_key, get_or_create_subscription

User = get_user_model()


class SeatError(Exception):
    def __init__(self, message: str, code: str = "seat_error"):
        super().__init__(message)
        self.code = code


def assert_desk_owner(user) -> None:
    get_or_create_subscription(user)
    if effective_tier_key(user) != "desk":
        raise SeatError("Multi-seat is only available on the Desk tier.", code="not_desk")


def seat_count(owner) -> int:
    """Accepted seats + owner."""
    return 1 + DeskMembership.objects.filter(
        owner=owner, accepted_at__isnull=False
    ).count()


def seat_slots_used(owner) -> int:
    """Owner + all invitations (pending or accepted) count toward the limit."""
    return 1 + DeskMembership.objects.filter(owner=owner).count()


def invite_seat(owner, email: str, role: str = DeskMembership.Role.MEMBER) -> DeskMembership:
    assert_desk_owner(owner)
    tier = user_tier(owner)
    if seat_slots_used(owner) >= tier.seats_included:
        raise SeatError(
            f"Seat limit reached ({tier.seats_included} included on Desk).",
            code="seat_limit",
        )
    email = email.lower().strip()
    try:
        member = User.objects.get(email__iexact=email)
    except User.DoesNotExist as exc:
        raise SeatError(
            "Invitee must already have a TRADΞOS account with this email.",
            code="user_not_found",
        ) from exc
    if member.id == owner.id:
        raise SeatError("Cannot invite yourself.", code="self_invite")
    if DeskMembership.objects.filter(owner=owner, member=member).exists():
        raise SeatError("Already invited.", code="duplicate")
    return DeskMembership.objects.create(
        owner=owner,
        member=member,
        role=role,
        invited_email=email,
        accepted_at=None,
    )


@transaction.atomic
def accept_seat(member, membership_id) -> DeskMembership:
    try:
        m = DeskMembership.objects.select_for_update().get(
            id=membership_id, member=member
        )
    except DeskMembership.DoesNotExist as exc:
        raise SeatError("Invitation not found.", code="not_found") from exc
    if m.accepted_at:
        return m
    m.accepted_at = timezone.now()
    m.save(update_fields=["accepted_at"])
    return m


def revoke_seat(owner, membership_id) -> None:
    assert_desk_owner(owner)
    deleted, _ = DeskMembership.objects.filter(owner=owner, id=membership_id).delete()
    if not deleted:
        raise SeatError("Membership not found.", code="not_found")


def list_seats(owner) -> list[dict]:
    rows = DeskMembership.objects.filter(owner=owner).select_related("member")
    return [
        {
            "id": str(r.id),
            "member_email": r.member.email,
            "role": r.role,
            "accepted": r.accepted_at is not None,
            "invited_at": r.invited_at.isoformat(),
            "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
        }
        for r in rows
    ]
