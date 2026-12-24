"""Admin registrations for the LinkForge URL shortener."""

from django.contrib import admin

from .models import ShortURL


@admin.register(ShortURL)
class ShortURLAdmin(admin.ModelAdmin):
    """Inspect shortened links in the Django admin."""

    list_display = ("short_code", "owner", "destination_url", "created_at")
    list_filter = ("created_at",)
    search_fields = ("short_code", "destination_url", "owner__username")
    readonly_fields = ("created_at", "updated_at")
