"""Admin registrations for guest identities and user accounts."""

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import GuestProfile, RateLimitBucket

User = get_user_model()


if admin.site.is_registered(User):
    admin.site.unregister(User)


@admin.register(User)
class LinkForgeUserAdmin(BaseUserAdmin):
    """Manage registered accounts while hiding guest shadow users."""

    def get_queryset(self, request):
        return super().get_queryset(request).filter(guest_profile__isnull=True)


@admin.register(GuestProfile)
class GuestProfileAdmin(admin.ModelAdmin):
    """Read-only guest metadata; token hashes and shadow users stay hidden."""

    list_display = ("id", "created_at", "last_seen_at", "expires_at", "is_expired")
    fields = ("created_at", "last_seen_at", "expires_at")
    readonly_fields = fields

    @admin.display(boolean=True, description="Expired")
    def is_expired(self, obj):
        return obj.is_expired()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RateLimitBucket)
class RateLimitBucketAdmin(admin.ModelAdmin):
    """Read-only rate-limit counter inspection without exposing key hashes."""

    list_display = ("scope", "window_start", "count", "expires_at")
    fields = ("scope", "window_start", "count", "expires_at")
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
