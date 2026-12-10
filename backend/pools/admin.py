from django.contrib import admin

from pools.models import Pool, PoolMember, PoolTransaction, Proposal


@admin.register(Pool)
class PoolAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "status", "manager", "units_outstanding", "nav_per_unit",
                    "real_money")
    list_filter = ("kind", "status", "real_money")


admin.site.register(PoolMember)
admin.site.register(PoolTransaction)
admin.site.register(Proposal)
