"""Guest identity helpers for LinkForge.

Raw guest tokens live only in the server-side Django session. The database
stores SHA-256 hashes so a leaked guest profile cannot be used to reclaim a
session token directly.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import GuestProfile

GUEST_TOKEN_SESSION_KEY = "guest_token"
GUEST_TOKEN_BYTES = 32
GUEST_SHADOW_USERNAME_PREFIX = "guest_"
MAX_GUEST_CREATION_ATTEMPTS = 5


def generate_guest_token():
    """Return a cryptographically secure random guest token."""
    return secrets.token_urlsafe(GUEST_TOKEN_BYTES)


def hash_guest_token(raw_token):
    """Return the SHA-256 hex digest stored for a raw guest token."""
    if not isinstance(raw_token, str):
        raise TypeError("Guest tokens must be strings.")
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def is_guest_shadow_user(user):
    """Return whether ``user`` is an internal inactive guest placeholder account."""
    return (
        isinstance(getattr(user, "username", None), str)
        and user.username.startswith(GUEST_SHADOW_USERNAME_PREFIX)
        and user.email == ""
        and user.is_active is False
        and user.is_staff is False
        and user.is_superuser is False
        and not user.has_usable_password()
    )


def guest_ttl():
    """Return the configured sliding guest management lifetime."""
    return timedelta(days=settings.GUEST_SESSION_TTL_DAYS)


def guest_ttl_seconds():
    """Return the guest lifetime as whole seconds for Django sessions."""
    return int(guest_ttl().total_seconds())


def create_guest_identity(*, now=None):
    """Create an inactive shadow user and guest profile atomically.

    Returns ``(profile, raw_token)``. The raw token is never stored in the
    database; callers must bind it to the server-side session immediately.
    """
    now = now or timezone.now()
    expires_at = now + guest_ttl()
    user_model = get_user_model()
    last_error = None

    for _ in range(MAX_GUEST_CREATION_ATTEMPTS):
        raw_token = generate_guest_token()
        token_hash = hash_guest_token(raw_token)
        if GuestProfile.objects.filter(token_hash=token_hash).exists():
            continue

        username = f"{GUEST_SHADOW_USERNAME_PREFIX}{secrets.token_hex(16)}"
        try:
            with transaction.atomic():
                user = user_model(
                    username=username,
                    email="",
                    is_active=False,
                )
                user.set_unusable_password()
                user.save()
                profile = GuestProfile.objects.create(
                    user=user,
                    token_hash=token_hash,
                    expires_at=expires_at,
                )
                return profile, raw_token
        except IntegrityError as exc:
            last_error = exc

    raise IntegrityError(
        f"Could not create a unique guest identity after {MAX_GUEST_CREATION_ATTEMPTS} attempts."
    ) from last_error


def bind_guest_session(request, profile, raw_token, *, now=None):
    """Bind a raw guest token to the current server-side session."""
    now = now or timezone.now()
    remaining = int((profile.expires_at - now).total_seconds())
    request.session[GUEST_TOKEN_SESSION_KEY] = raw_token
    request.session.set_expiry(max(remaining, 0))


def get_session_guest(request, *, now=None):
    """Return the active guest profile bound to the session, if any.

    Invalid, missing, or expired tokens are removed from the session. Expired
    profiles remain in the database so cleanup can handle them explicitly.
    """
    raw_token = request.session.get(GUEST_TOKEN_SESSION_KEY)
    if not isinstance(raw_token, str) or not raw_token:
        if GUEST_TOKEN_SESSION_KEY in request.session:
            request.session.pop(GUEST_TOKEN_SESSION_KEY, None)
        return None

    now = now or timezone.now()
    profile = (
        GuestProfile.objects.select_related("user")
        .filter(token_hash=hash_guest_token(raw_token), expires_at__gt=now)
        .first()
    )
    if profile is None:
        request.session.pop(GUEST_TOKEN_SESSION_KEY, None)
    return profile


def clear_guest_session(request):
    """Remove any guest token from the current session."""
    request.session.pop(GUEST_TOKEN_SESSION_KEY, None)


def refresh_guest_session(request, profile, *, now=None):
    """Extend a guest profile and its session using the sliding TTL."""
    now = now or timezone.now()
    profile.last_seen_at = now
    profile.expires_at = now + guest_ttl()
    profile.save(update_fields=["last_seen_at", "expires_at"])
    request.session.set_expiry(guest_ttl_seconds())
    return profile
