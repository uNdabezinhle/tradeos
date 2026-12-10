"""Wallet funding API: top-ups, bank accounts, withdrawals."""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from accounts.models import ControlAuditLog
from billing import providers
from wallet import funding
from wallet.models import PayoutMethod
from wallet.serializers import DepositSerializer, PayoutMethodSerializer, WithdrawalSerializer

ERROR_STATUS = {
    "funding_off": status.HTTP_403_FORBIDDEN,
    "not_found": status.HTTP_404_NOT_FOUND,
    "provider_error": status.HTTP_502_BAD_GATEWAY,
    "fx_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,
    "insufficient_cash": status.HTTP_409_CONFLICT,
    "not_cancellable": status.HTTP_409_CONFLICT,
    "commission_overdue": status.HTTP_409_CONFLICT,
}


class FundingThrottle(UserRateThrottle):
    rate = "30/hour"


def _err(exc: funding.FundingError) -> Response:
    return Response({"detail": str(exc), "code": exc.code},
                    status=ERROR_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST))


def _audit(request, action: str, detail: dict) -> None:
    ControlAuditLog.objects.create(user=request.user, action=action, detail=detail)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def overview(request):
    return Response(funding.overview(request.user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([FundingThrottle])
def create_deposit(request):
    try:
        dep, url = funding.start_deposit(request.user, request.data.get("amount_zar"),
                                         callback_url=str(request.data.get("callback_url") or ""))
    except funding.FundingError as exc:
        return _err(exc)
    _audit(request, "wallet.deposit_start", {"deposit_id": str(dep.id),
                                             "amount_zar": str(dep.amount_zar)})
    return Response({"deposit": DepositSerializer(dep).data, "authorization_url": url},
                    status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([FundingThrottle])
def verify_deposit(request, reference):
    try:
        dep = funding.verify_deposit(request.user, reference)
    except funding.FundingError as exc:
        return _err(exc)
    return Response(DepositSerializer(dep).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def banks(request):
    result = providers.paystack_list_banks()
    rows = [{"name": b.get("name"), "code": b.get("code")}
            for b in (result.get("data") or []) if isinstance(b, dict)]
    return Response({"banks": rows})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([FundingThrottle])
def add_payout_method(request):
    try:
        pm = funding.add_payout_method(
            request.user, account_name=request.data.get("account_name", ""),
            account_number=request.data.get("account_number", ""),
            bank_code=request.data.get("bank_code", ""),
        )
    except funding.FundingError as exc:
        return _err(exc)
    _audit(request, "wallet.payout_method_add", {"last4": pm.account_last4})
    return Response(PayoutMethodSerializer(pm).data, status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def remove_payout_method(request, method_id):
    updated = PayoutMethod.objects.filter(pk=method_id, user=request.user, active=True) \
        .update(active=False)
    if not updated:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    _audit(request, "wallet.payout_method_remove", {"id": str(method_id)})
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([FundingThrottle])
def create_withdrawal(request):
    try:
        w = funding.request_withdrawal(request.user, request.data.get("amount_usdt"),
                                       request.data.get("payout_method_id"))
    except funding.FundingError as exc:
        return _err(exc)
    _audit(request, "wallet.withdrawal_request", {"withdrawal_id": str(w.id),
                                                  "amount_usdt": str(w.amount_usdt)})
    return Response(WithdrawalSerializer(w).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def cancel_withdrawal(request, withdrawal_id):
    try:
        w = funding.cancel_withdrawal(request.user, withdrawal_id)
    except funding.FundingError as exc:
        return _err(exc)
    _audit(request, "wallet.withdrawal_cancel", {"withdrawal_id": str(w.id)})
    return Response(WithdrawalSerializer(w).data)
