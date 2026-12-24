"""Models for guest identity in LinkForge accounts."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class GuestProfile(models.Model):
    """A guest owner backed by an inactive shadow user and a hashed token."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="guest_profile",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Guest profile {self.pk}"

    def is_expired(self, *, now=None):
        """Return whether this guest profile has passed its expiry deadline."""
        return self.expires_at <= (now or timezone.now())
