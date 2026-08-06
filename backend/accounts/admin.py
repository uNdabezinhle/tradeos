from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from accounts.models import ControlAuditLog, User, VenueCredential


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("email",)
    list_display = ("email", "full_name", "country", "totp_enabled", "is_staff")
    search_fields = ("email", "full_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "country")}),
        ("Security", {"fields": ("totp_enabled", "live_trading_enabled")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),
    )
    filter_horizontal = ("groups", "user_permissions")


@admin.register(VenueCredential)
class VenueCredentialAdmin(admin.ModelAdmin):
    list_display = ("user", "venue", "label", "key_hint", "is_read_only")
    readonly_fields = ("ciphertext", "key_hint")


@admin.register(ControlAuditLog)
class ControlAuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "action", "bot_id")
    readonly_fields = ("user", "bot_id", "action", "detail", "created_at")
