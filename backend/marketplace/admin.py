from django.contrib import admin

from marketplace.models import CommissionCharge, Listing


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "commission_pct", "reveal_params", "status", "created_at")
    list_filter = ("status", "reveal_params")
    search_fields = ("title", "owner__email")


@admin.register(CommissionCharge)
class CommissionChargeAdmin(admin.ModelAdmin):
    list_display = ("listing", "subscriber", "commission", "creator_amount", "platform_fee",
                    "status", "created_at")
    list_filter = ("status",)
