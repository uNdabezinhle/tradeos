"""Wallet funding: Paystack top-ups (ZAR in → USDT cash) and withdrawals
(USDT cash → ZAR bank transfer).

Every money movement is a balanced ledger transaction:

    deposit credited   EXTERNAL(paystack) −usdt   user cash +usdt
    withdrawal held    user cash −usdt            HOLD(withdrawals) +usdt
    withdrawal paid    HOLD −usdt                 EXTERNAL(paystack) +usdt
    withdrawal undone  HOLD −usdt                 user cash +usdt

Mode: "off" (nothing allowed), "sandbox" (Paystack test key, or mocks in
DEBUG/tests: nothing real moves) or "live" (needs WALLET_FUNDING_ENABLED,
BILLING_ENABLED, LEGAL_LIVE_APPROVED and a live secret key). Holding client
money is regulated; live stays off until counsel signs off.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from billing import providers
from wallet import fx
from wallet.models import Account, Deposit, LedgerTransaction, PayoutMethod, Withdrawal
from wallet.services import account_balance, ensure_cash_account, post

ASSET = "USDT"
CENT = Decimal("0.01")
USDT_Q = Decimal("0.00000001")


class FundingError(Exception):
    def __init__(self, message: str, code: str = "funding_error"):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ mode
def mode() -> str:
    secret = providers.paystack_secret()
    live_ready = (
        getattr(settings, "WALLET_FUNDING_ENABLED", False)
        and getattr(settings, "BILLING_ENABLED", False)
        and getattr(settings, "LEGAL_LIVE_APPROVED", False)
        and secret.startswith("sk_live_")
    )
    if live_ready:
        return "live"
    if providers.paystack_is_test_key() or getattr(settings, "PAYSTACK_SANDBOX", False):
        return "sandbox"
    if not secret and (settings.DEBUG or getattr(settings, "TESTING", False)):
        return "sandbox"
    return "off"


def _require_on() -> str:
    m = mode()
    if m == "off":
        raise FundingError(
            "Adding and withdrawing real money is switched off on this server.", "funding_off"
        )
    return m


def _setting_dec(name: str, default: str) -> Decimal:
    return Decimal(str(getattr(settings, name, default)))


def limits() -> dict[str, str]:
    return {
        "min_deposit_zar": str(_setting_dec("WALLET_MIN_DEPOSIT_ZAR", "100")),
        "max_deposit_zar": str(_setting_dec("WALLET_MAX_DEPOSIT_ZAR", "50000")),
        "min_withdrawal_usdt": str(_setting_dec("WALLET_MIN_WITHDRAWAL_USDT", "10")),
        "max_withdrawal_usdt_per_day": str(
            _setting_dec("WALLET_MAX_WITHDRAWAL_USDT_PER_DAY", "5000")),
        "fx_spread_pct": str(fx.spread()),
    }


def _amount(raw: Any) -> Decimal:
    try:
        val = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise FundingError("Enter a valid amount.", "bad_amount") from exc
    if not val.is_finite() or val <= 0:
        raise FundingError("Enter a valid amount.", "bad_amount")
    return val


def _rate(fn) -> Decimal:
    try:
        return fn()
    except fx.FxUnavailable as exc:
        raise FundingError(str(exc), "fx_unavailable") from exc


# ------------------------------------------------------------------ accounts
def paystack_account() -> Account:
    account, _ = Account.objects.get_or_create(
        owner=None, type=Account.Type.EXTERNAL, asset=ASSET, label="paystack")
    return account


def hold_account() -> Account:
    account, _ = Account.objects.get_or_create(
        owner=None, type=Account.Type.HOLD, asset=ASSET, label="withdrawals")
    return account


# ------------------------------------------------------------------ deposits
def start_deposit(user, amount_zar_raw, *, callback_url: str = "") -> tuple[Deposit, str]:
    """Quote the rate, record a pending deposit and open a Paystack checkout.
    Returns the deposit and the URL to send the user to."""
    m = _require_on()
    amount_zar = _amount(amount_zar_raw).quantize(CENT)
    lo = _setting_dec("WALLET_MIN_DEPOSIT_ZAR", "100")
    hi = _setting_dec("WALLET_MAX_DEPOSIT_ZAR", "50000")
    if amount_zar < lo or amount_zar > hi:
        raise FundingError(f"Top-ups must be between R{lo} and R{hi}.", "out_of_range")
    rate = _rate(fx.deposit_rate)
    usdt = (amount_zar / rate).quantize(USDT_Q, rounding=ROUND_DOWN)
    dep = Deposit.objects.create(
        user=user, reference=f"dep_{uuid.uuid4().hex}", amount_zar=amount_zar,
        rate_zar_per_usdt=rate, amount_usdt=usdt, sandbox=(m != "live"),
    )
    result = providers.paystack_initialize(
        email=user.email, amount_kobo=int(amount_zar * 100), reference=dep.reference,
        metadata={"purpose": "wallet_deposit", "deposit_id": str(dep.id),
                  "user_id": str(user.id)},
        callback_url=callback_url,
    )
    url = (result.get("data") or {}).get("authorization_url")
    if not result.get("status") or not url:
        dep.status = Deposit.Status.FAILED
        dep.failure = str(result.get("message") or "Could not start the payment.")[:255]
        dep.save(update_fields=["status", "failure"])
        raise FundingError(dep.failure, "provider_error")
    return dep, url


def confirm_deposit(reference: str, data: dict[str, Any]) -> Deposit | None:
    """Credit a deposit from a verified Paystack transaction. Idempotent: a
    credited deposit is returned unchanged. Rejects amount/currency mismatches."""
    with transaction.atomic():
        dep = Deposit.objects.select_for_update().filter(reference=reference).first()
        if dep is None:
            return None
        if dep.status == Deposit.Status.CREDITED:
            return dep
        if (data or {}).get("status") != "success":
            return dep  # still pending at Paystack; nothing to do yet
        paid_cents = int((data or {}).get("amount") or 0)
        currency = str((data or {}).get("currency") or "").upper()
        if paid_cents != int(dep.amount_zar * 100) or currency != "ZAR":
            dep.status = Deposit.Status.FAILED
            dep.failure = (f"Paid amount {paid_cents / 100:.2f} {currency} doesn't match "
                           f"the R{dep.amount_zar} quoted; flagged for review.")
            dep.save(update_fields=["status", "failure"])
            return dep
        post(
            kind=LedgerTransaction.Kind.DEPOSIT,
            reference=f"deposit:{dep.id}",
            legs=[(paystack_account(), -dep.amount_usdt),
                  (ensure_cash_account(dep.user, ASSET), dep.amount_usdt)],
            memo=f"Top-up R{dep.amount_zar} @ {dep.rate_zar_per_usdt}"
                 + (" (sandbox)" if dep.sandbox else ""),
            asset=ASSET,
        )
        dep.status = Deposit.Status.CREDITED
        dep.credited_at = timezone.now()
        dep.failure = ""
        dep.save(update_fields=["status", "credited_at", "failure"])
    return dep


def verify_deposit(user, reference: str) -> Deposit:
    """Ask Paystack about a deposit (after the redirect) and credit it."""
    dep = Deposit.objects.filter(reference=reference, user=user).first()
    if dep is None:
        raise FundingError("Deposit not found.", "not_found")
    if dep.status != Deposit.Status.PENDING:
        return dep
    result = providers.paystack_verify(reference)
    if not result.get("status"):
        raise FundingError(str(result.get("message") or "Couldn't reach Paystack."),
                           "provider_error")
    return confirm_deposit(reference, result.get("data") or {}) or dep


def expire_stale_deposits(hours: int = 24) -> int:
    cutoff = timezone.now() - timedelta(hours=hours)
    return Deposit.objects.filter(status=Deposit.Status.PENDING, created_at__lt=cutoff) \
        .update(status=Deposit.Status.EXPIRED, failure="Payment not completed in time.")


# ------------------------------------------------------------------ payout methods
def add_payout_method(user, *, account_name: str, account_number: str,
                      bank_code: str) -> PayoutMethod:
    _require_on()
    number = "".join(ch for ch in str(account_number or "") if ch.isdigit())
    name = str(account_name or "").strip()[:128]
    if not (6 <= len(number) <= 16) or not name or not str(bank_code or "").strip():
        raise FundingError("Enter the account holder, bank and account number.", "bad_bank")
    result = providers.paystack_create_recipient(
        name=name, account_number=number, bank_code=str(bank_code).strip())
    data = result.get("data") or {}
    code = data.get("recipient_code")
    if not result.get("status") or not code:
        raise FundingError(str(result.get("message") or "Paystack rejected the account."),
                           "provider_error")
    details = data.get("details") or {}
    return PayoutMethod.objects.create(
        user=user, recipient_code=code, bank_name=str(details.get("bank_name") or "")[:128],
        account_name=str(details.get("account_name") or name)[:128],
        account_last4=number[-4:],
    )


# ------------------------------------------------------------------ withdrawals
def _withdrawn_today(user) -> Decimal:
    since = timezone.now() - timedelta(hours=24)
    total = Withdrawal.objects.filter(
        user=user, created_at__gte=since,
        status__in=[Withdrawal.Status.REQUESTED, Withdrawal.Status.PROCESSING,
                    Withdrawal.Status.PAID],
    ).aggregate(s=Sum("amount_usdt"))["s"]
    return total or Decimal("0")


def request_withdrawal(user, amount_raw, payout_method_id) -> Withdrawal:
    """Hold the USDT now; staff approve and Paystack pays the rand."""
    m = _require_on()
    amount = _amount(amount_raw).quantize(USDT_Q, rounding=ROUND_DOWN)
    if amount < _setting_dec("WALLET_MIN_WITHDRAWAL_USDT", "10"):
        raise FundingError(
            f"The minimum withdrawal is {limits()['min_withdrawal_usdt']} USDT.", "too_small")
    daily = _setting_dec("WALLET_MAX_WITHDRAWAL_USDT_PER_DAY", "5000")
    if _withdrawn_today(user) + amount > daily:
        raise FundingError(f"That's over the {daily} USDT daily withdrawal limit.",
                           "daily_limit")
    method = PayoutMethod.objects.filter(pk=payout_method_id, user=user, active=True).first()
    if method is None:
        raise FundingError("Choose one of your bank accounts.", "no_payout_method")
    from marketplace.services import has_overdue

    if has_overdue(user):
        raise FundingError("Settle your overdue marketplace commission first.",
                           "commission_overdue")
    rate = _rate(fx.withdrawal_rate)
    with transaction.atomic():
        cash = ensure_cash_account(user, ASSET)
        Account.objects.select_for_update().get(pk=cash.pk)
        balance = account_balance(cash)
        if balance < amount:
            raise FundingError("Not enough free cash. Withdraw from bots first.",
                               "insufficient_cash")
        if m == "live":
            from wallet.demo_cash import seeded_total

            if balance - seeded_total(cash) < amount:
                raise FundingError("Demo cash can't be withdrawn — only money you added.",
                                   "demo_cash")
        w = Withdrawal.objects.create(
            user=user, payout_method=method, amount_usdt=amount, rate_zar_per_usdt=rate,
            amount_zar=(amount * rate).quantize(CENT, rounding=ROUND_DOWN),
            sandbox=(m != "live"),
        )
        post(kind=LedgerTransaction.Kind.WITHDRAWAL, reference=f"withdrawal-hold:{w.id}",
             legs=[(cash, -amount), (hold_account(), amount)],
             memo=f"Withdrawal requested to ••{method.account_last4}", asset=ASSET)
    return w


def _release(w: Withdrawal, status: str, note: str) -> Withdrawal:
    """Return held funds to the user's cash (cancel / reject / failed transfer)."""
    post(kind=LedgerTransaction.Kind.WITHDRAWAL, reference=f"withdrawal-release:{w.id}",
         legs=[(hold_account(), -w.amount_usdt),
               (ensure_cash_account(w.user, ASSET), w.amount_usdt)],
         memo=f"Withdrawal {status}: funds returned", asset=ASSET)
    w.status = status
    w.note = note[:255]
    w.save(update_fields=["status", "note", "updated_at"])
    return w


def cancel_withdrawal(user, withdrawal_id) -> Withdrawal:
    with transaction.atomic():
        w = Withdrawal.objects.select_for_update().filter(pk=withdrawal_id, user=user).first()
        if w is None:
            raise FundingError("Withdrawal not found.", "not_found")
        if w.status != Withdrawal.Status.REQUESTED:
            raise FundingError("Only withdrawals still waiting for review can be cancelled.",
                               "not_cancellable")
        return _release(w, Withdrawal.Status.CANCELLED, "Cancelled by you.")


def reject_withdrawal(w: Withdrawal, staff, note: str) -> Withdrawal:
    with transaction.atomic():
        w = Withdrawal.objects.select_for_update().get(pk=w.pk)
        if w.status != Withdrawal.Status.REQUESTED:
            raise FundingError("Only requested withdrawals can be rejected.", "bad_state")
        w.reviewed_by = staff
        w.save(update_fields=["reviewed_by"])
        return _release(w, Withdrawal.Status.REJECTED, note or "Rejected on review.")


def approve_withdrawal(w: Withdrawal, staff) -> Withdrawal:
    """Staff approval sends the Paystack transfer. The payout is final only
    when Paystack confirms it (transfer webhook)."""
    _require_on()
    with transaction.atomic():
        w = Withdrawal.objects.select_for_update().get(pk=w.pk)
        if w.status != Withdrawal.Status.REQUESTED:
            raise FundingError("Only requested withdrawals can be approved.", "bad_state")
        if staff is not None and staff.pk == w.user_id:
            raise FundingError("You can't approve your own withdrawal.", "self_approval")
        result = providers.paystack_transfer(
            amount_cents=int(w.amount_zar * 100), recipient_code=w.payout_method.recipient_code,
            reference=w.reference, reason="TRADEOS wallet withdrawal",
        )
        data = result.get("data") or {}
        w.reviewed_by = staff
        if not result.get("status"):
            w.save(update_fields=["reviewed_by"])
            return _release(w, Withdrawal.Status.FAILED,
                            str(result.get("message") or "Transfer refused by Paystack."))
        w.status = Withdrawal.Status.PROCESSING
        w.transfer_code = str(data.get("transfer_code") or "")[:64]
        w.save(update_fields=["status", "transfer_code", "reviewed_by", "updated_at"])
        if str(data.get("status")) == "success":
            return _mark_paid(w)
    return w


def _mark_paid(w: Withdrawal) -> Withdrawal:
    post(kind=LedgerTransaction.Kind.WITHDRAWAL, reference=f"withdrawal-paid:{w.id}",
         legs=[(hold_account(), -w.amount_usdt), (paystack_account(), w.amount_usdt)],
         memo=f"Withdrawal paid R{w.amount_zar}", asset=ASSET)
    w.status = Withdrawal.Status.PAID
    w.save(update_fields=["status", "updated_at"])
    return w


def handle_transfer_event(event: str, data: dict[str, Any]) -> Withdrawal | None:
    """Paystack transfer.success / transfer.failed / transfer.reversed."""
    ref = str((data or {}).get("reference") or "")
    if not ref.startswith("wd_"):
        return None
    try:
        wid = uuid.UUID(hex=ref[3:])
    except ValueError:
        return None
    with transaction.atomic():
        w = Withdrawal.objects.select_for_update().filter(pk=wid).first()
        if w is None:
            return None
        if event == "transfer.success" and w.status == Withdrawal.Status.PROCESSING:
            return _mark_paid(w)
        if event in ("transfer.failed", "transfer.reversed") and w.status in (
            Withdrawal.Status.PROCESSING,
        ):
            return _release(w, Withdrawal.Status.FAILED,
                            f"Paystack reported {event.split('.')[1]}; funds returned.")
        if event == "transfer.reversed" and w.status == Withdrawal.Status.PAID:
            # Money came back after we booked it paid: credit the user again.
            post(kind=LedgerTransaction.Kind.WITHDRAWAL,
                 reference=f"withdrawal-reversed:{w.id}",
                 legs=[(paystack_account(), -w.amount_usdt),
                       (ensure_cash_account(w.user, ASSET), w.amount_usdt)],
                 memo="Withdrawal reversed by bank: funds returned", asset=ASSET)
            w.status = Withdrawal.Status.FAILED
            w.note = "Reversed by the bank after payment; funds returned."
            w.save(update_fields=["status", "note", "updated_at"])
    return w


# ------------------------------------------------------------------ summary
def overview(user) -> dict[str, Any]:
    from wallet.serializers import DepositSerializer, PayoutMethodSerializer, WithdrawalSerializer

    m = mode()
    rates: dict[str, str | None] = {"deposit": None, "withdrawal": None}
    if m != "off":
        try:
            rates = {"deposit": str(fx.deposit_rate()), "withdrawal": str(fx.withdrawal_rate())}
        except fx.FxUnavailable:
            pass
    return {
        "mode": m,
        "asset": ASSET,
        "cash": str(account_balance(ensure_cash_account(user, ASSET))),
        "rates_zar_per_usdt": rates,
        "limits": limits(),
        "payout_methods": PayoutMethodSerializer(
            user.payout_methods.filter(active=True), many=True).data,
        "deposits": DepositSerializer(user.deposits.all()[:10], many=True).data,
        "withdrawals": WithdrawalSerializer(user.withdrawals.all()[:10], many=True).data,
        "note": {
            "off": "Adding or withdrawing real money isn't available on this server.",
            "sandbox": "Sandbox: payments use Paystack test mode. No real money moves.",
            "live": "Real money. Top-ups are converted to USDT at the quoted rate.",
        }[m],
    }
