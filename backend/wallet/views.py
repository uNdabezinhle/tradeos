"""Wallet API."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.conf import settings
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from bots.models import Bot
from wallet.models import Account
from wallet.services import (
    LedgerError,
    account_balance,
    allocate_to_bot,
    deallocate_from_bot,
    ensure_cash_account,
    seed_cash,
)


class AccountListView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        ensure_cash_account(request.user)
        accounts = Account.objects.filter(owner=request.user)
        payload = []
        cash_balance = Decimal("0")
        allocated = Decimal("0")
        for acct in accounts:
            bal = account_balance(acct)
            if acct.type == Account.Type.USER_CASH:
                cash_balance = bal
            if acct.type == Account.Type.BOT_ALLOCATION:
                allocated += bal
            payload.append(
                {
                    "id": str(acct.id),
                    "type": acct.type,
                    "asset": acct.asset,
                    "label": acct.label,
                    "balance": str(bal),
                }
            )
        for row in payload:
            if row["type"] == Account.Type.USER_CASH:
                row["allocated"] = str(allocated)
                row["available"] = str(cash_balance)
        return Response(payload)


class AllocateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        bot_id = request.data.get("bot_id")
        amount_raw = request.data.get("amount")
        try:
            amount = Decimal(str(amount_raw))
        except (InvalidOperation, TypeError):
            return Response(
                {"detail": "Invalid amount."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            bot = Bot.objects.get(id=bot_id, owner=request.user)
        except Bot.DoesNotExist:
            return Response({"detail": "Bot not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            allocate_to_bot(request.user, bot, amount)
        except LedgerError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        bot.refresh_from_db()
        from bots.serializers import BotSerializer

        return Response(BotSerializer(bot).data)


class DeallocateView(APIView):
    """Withdraw capital from a stopped bot with no open position (FR-017)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        bot_id = request.data.get("bot_id")
        amount_raw = request.data.get("amount")
        try:
            amount = Decimal(str(amount_raw))
        except (InvalidOperation, TypeError):
            return Response(
                {"detail": "Invalid amount."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            bot = Bot.objects.get(id=bot_id, owner=request.user)
        except Bot.DoesNotExist:
            return Response({"detail": "Bot not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            deallocate_from_bot(request.user, bot, amount)
        except LedgerError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        bot.refresh_from_db()
        from bots.serializers import BotSerializer

        return Response(BotSerializer(bot).data)


class SeedCashView(APIView):
    """
    Demo/shadow seed only — available when DEBUG=True.
    Credits the authenticated user's cash account. Not real money (FR-016).
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if not settings.DEBUG:
            return Response(
                {"detail": "Seed cash is only available in development."},
                status=status.HTTP_403_FORBIDDEN,
            )
        amount_raw = request.data.get("amount", "10000")
        try:
            amount = Decimal(str(amount_raw))
        except (InvalidOperation, TypeError):
            return Response(
                {"detail": "Invalid amount."}, status=status.HTTP_400_BAD_REQUEST
            )
        if amount <= 0 or amount > Decimal("1000000"):
            return Response(
                {"detail": "Amount must be between 0 and 1,000,000."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        import uuid

        reference = f"api-seed:{request.user.id}:{uuid.uuid4()}"
        try:
            seed_cash(request.user, amount, reference=reference)
        except LedgerError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        cash = ensure_cash_account(request.user)
        return Response(
            {
                "balance": str(account_balance(cash)),
                "seeded": str(amount),
                "disclaimer": "Simulated ledger credit only. TRADΞOS does not hold client funds.",
            }
        )
