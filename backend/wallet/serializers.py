"""Wallet funding serializers (no bank numbers ever leave the server)."""

from __future__ import annotations

from rest_framework import serializers

from wallet.models import Deposit, PayoutMethod, Withdrawal


class DepositSerializer(serializers.ModelSerializer):
    class Meta:
        model = Deposit
        fields = ("id", "reference", "amount_zar", "rate_zar_per_usdt", "amount_usdt",
                  "status", "sandbox", "failure", "created_at", "credited_at")


class PayoutMethodSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayoutMethod
        fields = ("id", "bank_name", "account_name", "account_last4", "created_at")


class WithdrawalSerializer(serializers.ModelSerializer):
    account_last4 = serializers.CharField(source="payout_method.account_last4", read_only=True)

    class Meta:
        model = Withdrawal
        fields = ("id", "amount_usdt", "rate_zar_per_usdt", "amount_zar", "status", "sandbox",
                  "account_last4", "note", "created_at", "updated_at")
