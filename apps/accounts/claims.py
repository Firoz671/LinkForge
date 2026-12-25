"""Verified ownership transfer for guest-created short links.

A claim requires both an authenticated account and the raw guest token stored
only in the current server-side session. Links move inside one transaction so
short codes, destinations, creation metadata, click counts, and click history
are preserved.
"""

from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.shortener.models import ShortURL

from .guest import clear_guest_session, get_session_guest
from .models import GuestProfile


class ClaimUnavailableError(Exception):
    """Raised when there are no claimable guest links for the session."""


class ClaimExpiredError(ClaimUnavailableError):
    """Raised when the guest management window has expired."""


@dataclass(frozen=True)
class PendingGuestClaim:
    """Summary of guest links waiting to be claimed in the current session."""

    profile: GuestProfile
    link_count: int


def get_pending_guest_claim(request, *, now=None):
    """Return the active pending guest claim for an authenticated request.

    Invalid, expired, or empty guest sessions are cleared lazily. Anonymous
    requests never resolve a pending claim.
    """
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return None

    profile = get_session_guest(request, now=now)
    if profile is None:
        return None

    if profile.user_id == user.pk:
        clear_guest_session(request)
        return None

    link_count = ShortURL.objects.filter(owner_id=profile.user_id).count()
    if link_count == 0:
        clear_guest_session(request)
        return None

    return PendingGuestClaim(profile=profile, link_count=link_count)


def claim_guest_links(*, user, profile_id, now=None):
    """Move every link owned by a guest profile to ``user`` atomically.

    The guest profile and its empty shadow user are removed so the same raw
    token cannot be replayed. Callers must resolve ``profile_id`` from the
    current session, never from untrusted request data.
    """
    if not getattr(user, "is_authenticated", False):
        raise ClaimUnavailableError("Authentication is required to claim guest links.")

    now = now or timezone.now()
    user_model = get_user_model()

    with transaction.atomic():
        try:
            profile = (
                GuestProfile.objects.select_for_update().select_related("user").get(pk=profile_id)
            )
        except GuestProfile.DoesNotExist as exc:
            raise ClaimUnavailableError(
                "These guest links are no longer available to claim."
            ) from exc

        if profile.expires_at <= now:
            raise ClaimExpiredError("This guest session has expired.")

        guest_user = user_model.objects.select_for_update().get(pk=profile.user_id)
        if guest_user.pk == user.pk:
            raise ClaimUnavailableError("These guest links already belong to your account.")

        links = ShortURL.objects.select_for_update().filter(owner_id=guest_user.pk)
        link_count = links.count()
        if link_count == 0:
            raise ClaimUnavailableError("These guest links are no longer available to claim.")

        links.update(owner_id=user.pk)

        # Delete the guest profile and the now-empty shadow user. The links
        # were transferred above, so click history remains attached to them.
        profile.delete()
        if not ShortURL.objects.filter(owner_id=guest_user.pk).exists():
            guest_user.delete()

        return link_count
