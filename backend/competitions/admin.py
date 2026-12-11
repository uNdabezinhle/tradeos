from django.contrib import admin

from competitions.models import Competition, Entry


@admin.register(Competition)
class CompetitionAdmin(admin.ModelAdmin):
    list_display = ("name", "phase", "starts_at", "ends_at", "venue", "metric")
    exclude = ("final_standings",)


@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ("competition", "nickname", "user", "final_rank")
