"""Owner resolution and guest-aware link creation services."""

import math
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from apps.accounts.guest import (
    GUEST_TOKEN_SESSION_KEY,
    bind_guest_session,
    create_guest_identity,
    get_session_guest,
    refresh_guest_session,
)
from apps.accounts.models import GuestProfile
from apps.accounts.throttling import (
    consume_limits,
    get_client_ip_hash,
    guest_creation_ip_rules,
    guest_creation_session_rules,
    guest_mutation_rules,
    guest_session_key_hash,
)

from .models import ShortURL


@dataclass(frozen=True)
class LinkOwner:
    """Resolved owner of short links for the current request."""

    user: object
    is_guest: bool
    profile: GuestProfile | None = None
    raw_token: str | None = None


class GuestLimitError(Exception):
    """Raised when a guest action exceeds an approved usage limit."""

    def __init__(self, message, *, retry_after=0):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


def resolve_link_owner(request, *, now=None):
    """Resolve the link owner for a request.

    Authenticated users always resolve to their own account and never fall
    back to a guest identity. Anonymous users resolve to a valid guest profile
    bound to their server-side session, or ``None`` when no valid guest exists.
    """
    if request.user.is_authenticated:
        return LinkOwner(user=request.user, is_guest=False)

    profile = get_session_guest(request, now=now)
    if profile is None:
        return None

    raw_token = request.session.get(GUEST_TOKEN_SESSION_KEY)
    return LinkOwner(
        user=profile.user,
        is_guest=True,
        profile=profile,
        raw_token=raw_token,
    )


def _rate_limit_error(decision, *, action="creating links"):
    retry_minutes = max(1, math.ceil(decision.retry_after / 60))
    minute_word = "minute" if retry_minutes == 1 else "minutes"
    return GuestLimitError(
        f"You're {action} too quickly. Please try again in about {retry_minutes} {minute_word}.",
        retry_after=decision.retry_after,
    )


def enforce_guest_mutation_limit(owner, *, now=None):
    """Consume the per-guest mutation allowance for edit/delete actions.

    Registered users are never throttled, so this is a no-op for them.
    """
    if not owner.is_guest:
        return None
    decision = consume_limits(
        guest_mutation_rules(guest_session_key_hash(owner.raw_token)),
        now=now,
    )
    if not decision.allowed:
        raise _rate_limit_error(decision, action="making changes")
    return decision


def _guest_link_limit_error():
    return GuestLimitError(
        f"Guest libraries can hold up to {settings.GUEST_MAX_ACTIVE_LINKS} links. "
        "Create a free account to keep more."
    )


def create_link_for_request(request, form):
    """Create a short link owned by the registered user or current guest.

    Guest destination validation is performed by the form before this service
    runs. Throttling is applied before any new guest identity is created, and
    guest identity plus link creation happen inside one transaction.
    """
    destination_url = form.cleaned_data["destination_url"]

    if request.user.is_authenticated:
        return ShortURL.objects.create_short_url(
            owner=request.user,
            destination_url=destination_url,
        )

    profile = get_session_guest(request)
    raw_token = request.session.get(GUEST_TOKEN_SESSION_KEY) if profile else None

    if profile is not None:
        if ShortURL.objects.filter(owner=profile.user).count() >= settings.GUEST_MAX_ACTIVE_LINKS:
            raise _guest_link_limit_error()

    ip_decision = consume_limits(guest_creation_ip_rules(get_client_ip_hash(request)))
    if not ip_decision.allowed:
        raise _rate_limit_error(ip_decision)

    if profile is not None:
        session_decision = consume_limits(
            guest_creation_session_rules(guest_session_key_hash(raw_token))
        )
        if not session_decision.allowed:
            raise _rate_limit_error(session_decision)
        with transaction.atomic():
            if (
                ShortURL.objects.filter(owner=profile.user).count()
                >= settings.GUEST_MAX_ACTIVE_LINKS
            ):
                raise _guest_link_limit_error()
            link = ShortURL.objects.create_short_url(
                owner=profile.user,
                destination_url=destination_url,
            )
        refresh_guest_session(request, profile)
        return link

    with transaction.atomic():
        profile, raw_token = create_guest_identity()
        session_decision = consume_limits(
            guest_creation_session_rules(guest_session_key_hash(raw_token))
        )
        if not session_decision.allowed:
            raise _rate_limit_error(session_decision)
        link = ShortURL.objects.create_short_url(
            owner=profile.user,
            destination_url=destination_url,
        )

    bind_guest_session(request, profile, raw_token)
    return link
