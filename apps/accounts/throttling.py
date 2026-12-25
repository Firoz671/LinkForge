"""Database-backed fixed-window throttling for guest actions.

Buckets store HMAC-SHA256 hashes instead of raw IP addresses or guest tokens.
Registered-user actions do not consult this module.
"""

import hashlib
import hmac
import ipaddress
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from .models import RateLimitBucket

MAX_BUCKET_UPDATE_ATTEMPTS = 5

GUEST_CREATE_SESSION_SCOPE = "guest_create_session"
GUEST_CREATE_IP_HOURLY_SCOPE = "guest_create_ip_hourly"
GUEST_CREATE_IP_DAILY_SCOPE = "guest_create_ip_daily"
GUEST_MUTATION_HOURLY_SCOPE = "guest_mutation_hourly"
GUEST_CLAIM_HOURLY_SCOPE = "guest_claim_hourly"


@dataclass(frozen=True)
class LimitRule:
    """One fixed-window rule to consume for an action."""

    scope: str
    key_hash: str
    limit: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of consuming a rate-limit rule."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    scope: str


def hash_rate_limit_key(kind, value):
    """Return a keyed HMAC-SHA256 digest for a rate-limit identifier."""
    if not isinstance(kind, str) or not kind:
        raise ValueError("Rate-limit key kind must be a non-empty string.")
    if not isinstance(value, str) or not value:
        raise ValueError("Rate-limit key value must be a non-empty string.")
    message = f"{kind}:{value}".encode()
    secret = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _normalize_ip(value):
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def get_client_ip(request):
    """Return the normalized client IP, honoring X-Forwarded-For only if configured."""
    remote_raw = request.META.get("REMOTE_ADDR", "")
    remote = _normalize_ip(remote_raw)
    fallback = remote or remote_raw.strip() or "unknown"
    trusted_proxy_count = settings.TRUSTED_PROXY_COUNT
    if trusted_proxy_count <= 0:
        return fallback

    forwarded_raw = request.META.get("HTTP_X_FORWARDED_FOR", "")
    forwarded = [part.strip() for part in forwarded_raw.split(",") if part.strip()]
    if len(forwarded) < trusted_proxy_count:
        return fallback

    chain = [*forwarded, remote_raw]
    trusted_hops = chain[-trusted_proxy_count:]
    candidate = chain[-trusted_proxy_count - 1]
    if not all(_normalize_ip(hop) for hop in trusted_hops):
        return fallback
    normalized_candidate = _normalize_ip(candidate)
    if normalized_candidate is None:
        return fallback
    return normalized_candidate


def get_client_ip_hash(request):
    """Return the HMAC hash used to rate limit the request's client IP."""
    return hash_rate_limit_key("ip", get_client_ip(request))


def guest_session_key_hash(raw_token):
    """Return the HMAC hash used to rate limit a guest session."""
    return hash_rate_limit_key("guest-session", raw_token)


def account_key_hash(user):
    """Return the HMAC hash used to rate limit a signed-in account."""
    user_id = getattr(user, "pk", user)
    return hash_rate_limit_key("account", str(user_id))


def _window_start(now, window_seconds):
    epoch = int(now.timestamp())
    aligned_epoch = epoch - (epoch % window_seconds)
    return datetime.fromtimestamp(aligned_epoch, tz=UTC)


def _increment_bucket(scope, key_hash, window_start, expires_at):
    """Atomically increment a bucket, creating it if the window is new."""
    last_error = None
    for _ in range(MAX_BUCKET_UPDATE_ATTEMPTS):
        updated = RateLimitBucket.objects.filter(
            scope=scope,
            key_hash=key_hash,
            window_start=window_start,
        ).update(count=F("count") + 1)
        if updated:
            return RateLimitBucket.objects.get(
                scope=scope,
                key_hash=key_hash,
                window_start=window_start,
            )
        try:
            with transaction.atomic():
                return RateLimitBucket.objects.create(
                    scope=scope,
                    key_hash=key_hash,
                    window_start=window_start,
                    count=1,
                    expires_at=expires_at,
                )
        except IntegrityError as exc:
            last_error = exc
    raise IntegrityError(
        f"Could not update rate-limit bucket after {MAX_BUCKET_UPDATE_ATTEMPTS} attempts."
    ) from last_error


def consume_limit(scope, key_hash, limit, window_seconds, *, now=None):
    """Consume one unit from a fixed-window counter and return the decision."""
    if not scope or not key_hash:
        raise ValueError("Rate-limit scope and key hash must be non-empty.")
    if limit <= 0 or window_seconds <= 0:
        raise ValueError("Rate-limit limits and windows must be positive.")
    now = now or timezone.now()
    window_start = _window_start(now, window_seconds)
    expires_at = window_start + timedelta(seconds=window_seconds)
    bucket = _increment_bucket(scope, key_hash, window_start, expires_at)
    allowed = bucket.count <= limit
    remaining = max(limit - bucket.count, 0)
    retry_after = 0
    if not allowed:
        retry_after = max(1, math.ceil((expires_at - now).total_seconds()))
    return RateLimitDecision(
        allowed=allowed,
        limit=limit,
        remaining=remaining,
        retry_after=retry_after,
        scope=scope,
    )


def consume_limits(rules, *, now=None):
    """Consume several rules in order and return the first denial."""
    rules = tuple(rules)
    if not rules:
        raise ValueError("At least one rate-limit rule is required.")
    decision = None
    for rule in rules:
        decision = consume_limit(
            rule.scope,
            rule.key_hash,
            rule.limit,
            rule.window_seconds,
            now=now,
        )
        if not decision.allowed:
            return decision
    return decision


def delete_expired_buckets(*, now=None):
    """Delete rate-limit buckets whose window has ended."""
    now = now or timezone.now()
    deleted, _ = RateLimitBucket.objects.filter(expires_at__lte=now).delete()
    return deleted


def guest_creation_ip_rules(ip_hash):
    """Return the hourly and daily IP rules for guest link creation."""
    return (
        LimitRule(
            scope=GUEST_CREATE_IP_HOURLY_SCOPE,
            key_hash=ip_hash,
            limit=settings.GUEST_CREATE_IP_HOURLY_LIMIT,
            window_seconds=settings.HOURLY_WINDOW_SECONDS,
        ),
        LimitRule(
            scope=GUEST_CREATE_IP_DAILY_SCOPE,
            key_hash=ip_hash,
            limit=settings.GUEST_CREATE_IP_DAILY_LIMIT,
            window_seconds=settings.DAILY_WINDOW_SECONDS,
        ),
    )


def guest_creation_session_rules(session_key_hash):
    """Return the per-guest-session creation rule."""
    return (
        LimitRule(
            scope=GUEST_CREATE_SESSION_SCOPE,
            key_hash=session_key_hash,
            limit=settings.GUEST_CREATE_SESSION_LIMIT,
            window_seconds=settings.GUEST_CREATE_SESSION_WINDOW_SECONDS,
        ),
    )


def guest_mutation_rules(guest_key_hash):
    """Return the per-guest mutation rule."""
    return (
        LimitRule(
            scope=GUEST_MUTATION_HOURLY_SCOPE,
            key_hash=guest_key_hash,
            limit=settings.GUEST_MUTATION_HOURLY_LIMIT,
            window_seconds=settings.HOURLY_WINDOW_SECONDS,
        ),
    )


def guest_claim_rules(account_key_hash):
    """Return the per-account claim attempt rule."""
    return (
        LimitRule(
            scope=GUEST_CLAIM_HOURLY_SCOPE,
            key_hash=account_key_hash,
            limit=settings.GUEST_CLAIM_HOURLY_LIMIT,
            window_seconds=settings.HOURLY_WINDOW_SECONDS,
        ),
    )
