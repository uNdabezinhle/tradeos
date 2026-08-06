from django.contrib import admin

from bots.models import Bot, EquitySnapshot, Position, RiskRejection, Trade


@admin.register(Bot)
class BotAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "owner",
        "strategy_key",
        "execution_mode",
        "status",
        "allocation",
    )
    list_filter = ("status", "execution_mode", "venue")


@admin.register(Trade)
class TradeAdmin(admin.ModelAdmin):
    list_display = ("executed_at", "bot", "side", "quantity", "price", "signal_reason")
    readonly_fields = [f.name for f in Trade._meta.fields]


@admin.register(Position)
class PositionAdmin(admin.ModelAdmin):
    list_display = ("bot", "symbol", "quantity", "average_entry", "realised_pnl")


@admin.register(EquitySnapshot)
class EquitySnapshotAdmin(admin.ModelAdmin):
    list_display = ("bot", "equity", "taken_at")


@admin.register(RiskRejection)
class RiskRejectionAdmin(admin.ModelAdmin):
    list_display = ("created_at", "bot", "reason")
