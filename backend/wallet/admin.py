from django.contrib import admin, messages

from wallet.models import Account, Deposit, LedgerEntry, LedgerTransaction, PayoutMethod, Withdrawal


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("owner", "type", "asset", "label")


class LedgerEntryInline(admin.TabularInline):
    model = LedgerEntry
    extra = 0
    readonly_fields = ("account", "amount", "asset", "created_at")


@admin.register(LedgerTransaction)
class LedgerTransactionAdmin(admin.ModelAdmin):
    list_display = ("reference", "kind", "created_at")
    inlines = [LedgerEntryInline]
    readonly_fields = ("reference", "kind", "memo", "created_at")


@admin.register(Deposit)
class DepositAdmin(admin.ModelAdmin):
    list_display = ("reference", "user", "amount_zar", "amount_usdt", "status", "sandbox",
                    "created_at")
    list_filter = ("status", "sandbox")
    readonly_fields = [f.name for f in Deposit._meta.fields]


@admin.register(PayoutMethod)
class PayoutMethodAdmin(admin.ModelAdmin):
    list_display = ("user", "bank_name", "account_last4", "active", "created_at")
    readonly_fields = ("recipient_code", "account_last4")


@admin.register(Withdrawal)
class WithdrawalAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "amount_usdt", "amount_zar", "status", "sandbox",
                    "created_at")
    list_filter = ("status", "sandbox")
    readonly_fields = [f.name for f in Withdrawal._meta.fields]
    actions = ["approve", "reject"]

    @admin.action(description="Approve and send the Paystack transfer")
    def approve(self, request, queryset):
        from wallet.funding import FundingError, approve_withdrawal

        for w in queryset:
            try:
                w = approve_withdrawal(w, request.user)
                self.message_user(request, f"{w.id}: {w.status}")
            except FundingError as exc:
                self.message_user(request, f"{w.id}: {exc}", level=messages.ERROR)

    @admin.action(description="Reject and return the funds")
    def reject(self, request, queryset):
        from wallet.funding import FundingError, reject_withdrawal

        for w in queryset:
            try:
                reject_withdrawal(w, request.user, "Rejected on review.")
            except FundingError as exc:
                self.message_user(request, f"{w.id}: {exc}", level=messages.ERROR)
