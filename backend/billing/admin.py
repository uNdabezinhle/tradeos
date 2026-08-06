from django.contrib import admin

from billing.models import BillingEvent, Subscription


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "tier", "status", "provider", "current_period_end")
    list_filter = ("tier", "status", "provider")


@admin.register(BillingEvent)
class BillingEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "provider", "event_type", "external_id", "user")
    readonly_fields = ("payload", "created_at")
