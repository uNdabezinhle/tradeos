from django.contrib import admin

from wallet.models import Account, LedgerEntry, LedgerTransaction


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
