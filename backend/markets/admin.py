from django.contrib import admin

from markets.models import EconomicEvent, PremiumAlert, WatchAlert


@admin.register(EconomicEvent)
class EconomicEventAdmin(admin.ModelAdmin):
    list_display = ("title", "region", "impact", "at")
    list_filter = ("region", "impact")


admin.site.register(PremiumAlert)
admin.site.register(WatchAlert)
