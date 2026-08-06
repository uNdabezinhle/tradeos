"""Desk seats + API key management views."""

from __future__ import annotations

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ControlAuditLog
from billing.api_keys import ApiKeyError, create_api_key, revoke_api_key
from billing.enforcement import user_tier
from billing.models import ApiKey
from billing.seats import (
    SeatError,
    accept_seat,
    assert_desk_owner,
    invite_seat,
    list_seats,
    revoke_seat,
    seat_count,
)


class SeatListInviteView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            assert_desk_owner(request.user)
        except SeatError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code, "seats": []},
                status=status.HTTP_403_FORBIDDEN,
            )
        tier = user_tier(request.user)
        return Response(
            {
                "seats_used": seat_count(request.user),
                "seats_included": tier.seats_included,
                "members": list_seats(request.user),
            }
        )

    def post(self, request):
        email = request.data.get("email", "")
        role = request.data.get("role", "member")
        try:
            m = invite_seat(request.user, email, role=role)
        except SeatError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ControlAuditLog.objects.create(
            user=request.user,
            action="desk.invite",
            detail={"member": email, "id": str(m.id)},
        )
        return Response(
            {"id": str(m.id), "email": email, "status": "invited"},
            status=status.HTTP_201_CREATED,
        )


class SeatAcceptView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, membership_id):
        try:
            m = accept_seat(request.user, membership_id)
        except SeatError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                "id": str(m.id),
                "accepted_at": m.accepted_at.isoformat() if m.accepted_at else None,
            }
        )


class SeatRevokeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, membership_id):
        try:
            revoke_seat(request.user, membership_id)
        except SeatError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"revoked": True})


class ApiKeyListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        rows = ApiKey.objects.filter(user=request.user, revoked_at__isnull=True)
        return Response(
            [
                {
                    "id": str(k.id),
                    "name": k.name,
                    "prefix": k.prefix,
                    "created_at": k.created_at.isoformat(),
                    "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None,
                }
                for k in rows
            ]
        )

    def post(self, request):
        name = request.data.get("name", "default")
        try:
            row, raw = create_api_key(request.user, name=name)
        except ApiKeyError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_403_FORBIDDEN,
            )
        ControlAuditLog.objects.create(
            user=request.user, action="api_key.created", detail={"id": str(row.id)}
        )
        return Response(
            {
                "id": str(row.id),
                "name": row.name,
                "prefix": row.prefix,
                "key": raw,
                "detail": "Store this key now — it will not be shown again.",
            },
            status=status.HTTP_201_CREATED,
        )


class ApiKeyRevokeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key_id):
        try:
            revoke_api_key(request.user, key_id)
        except ApiKeyError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response({"revoked": True})
