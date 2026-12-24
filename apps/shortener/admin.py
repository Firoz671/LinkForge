"""Admin registrations for the LinkForge URL shortener."""

from django.contrib import admin

from .models import Click, ShortURL


@admin.register(ShortURL)
class ShortURLAdmin(admin.ModelAdmin):
    """Inspect shortened links in the Django admin."""

    list_display = ("short_code", "owner", "destination_url", "click_count", "created_at")
    list_filter = ("created_at",)
    search_fields = ("short_code", "destination_url", "owner__username")
    readonly_fields = ("click_count", "created_at", "updated_at")


@admin.register(Click)
class ClickAdmin(admin.ModelAdmin):
    """Read-only inspection of recorded clicks."""

    list_display = ("short_url", "clicked_at")
    list_filter = ("clicked_at",)
    search_fields = ("short_url__short_code", "short_url__destination_url")
    readonly_fields = ("short_url", "clicked_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
