"""Tests for guest action rate limiting."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

import pytest
from django.db import IntegrityError, transaction
from django.test import RequestFactory, override_settings
from django.utils import timezone

from apps.accounts.models import RateLimitBucket
from apps.accounts.throttling import (
    GUEST_CLAIM_HOURLY_SCOPE,
    GUEST_CREATE_IP_DAILY_SCOPE,
    GUEST_CREATE_IP_HOURLY_SCOPE,
    GUEST_CREATE_SESSION_SCOPE,
    GUEST_MUTATION_HOURLY_SCOPE,
    LimitRule,
    consume_limit,
    consume_limits,
    delete_expired_buckets,
    get_client_ip,
    get_client_ip_hash,
    guest_claim_rules,
    guest_creation_ip_rules,
    guest_creation_session_rules,
    guest_mutation_rules,
    guest_session_key_hash,
    hash_rate_limit_key,
)

pytestmark = pytest.mark.django_db


def test_hash_rate_limit_key_is_keyed_hmac_sha256(settings):
    raw_value = "203.0.113.10"

    digest = hash_rate_limit_key("ip", raw_value)

    expected = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"ip:{raw_value}".encode(),
        hashlib.sha256,
    ).hexdigest()
    assert digest == expected
    assert len(digest) == 64
    assert raw_value not in digest


def test_hash_rate_limit_key_is_deterministic_and_separated_by_kind_and_value():
    first = hash_rate_limit_key("ip", "203.0.113.10")
    second = hash_rate_limit_key("ip", "203.0.113.10")
    other_kind = hash_rate_limit_key("guest-session", "203.0.113.10")
    other_value = hash_rate_limit_key("ip", "203.0.113.11")

    assert first == second
    assert first != other_kind
    assert first != other_value


@override_settings(SECRET_KEY="a-different-secret-key")
def test_hash_rate_limit_key_changes_with_secret_key(settings):
    first = hash_rate_limit_key("ip", "203.0.113.10")
    settings.SECRET_KEY = "another-secret-key"
    second = hash_rate_limit_key("ip", "203.0.113.10")

    assert first != second


@pytest.mark.parametrize(
    ("kind", "value"),
    [("", "value"), ("ip", ""), (None, "value"), ("ip", None), (123, "value")],
)
def test_hash_rate_limit_key_rejects_empty_or_invalid_inputs(kind, value):
    with pytest.raises(ValueError):
        hash_rate_limit_key(kind, value)


def test_get_client_ip_uses_remote_addr_by_default_and_ignores_forwarded_header():
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="203.0.113.7",
        HTTP_X_FORWARDED_FOR="198.51.100.99",
    )

    assert get_client_ip(request) == "203.0.113.7"


@override_settings(TRUSTED_PROXY_COUNT=1)
def test_get_client_ip_uses_forwarded_header_when_one_proxy_is_trusted():
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="10.0.0.2",
        HTTP_X_FORWARDED_FOR="198.51.100.10",
    )

    assert get_client_ip(request) == "198.51.100.10"


@override_settings(TRUSTED_PROXY_COUNT=1)
def test_get_client_ip_takes_rightmost_untrusted_entry_for_one_trusted_proxy():
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="10.0.0.2",
        HTTP_X_FORWARDED_FOR="198.51.100.10, 203.0.113.5",
    )

    assert get_client_ip(request) == "203.0.113.5"


@override_settings(TRUSTED_PROXY_COUNT=2)
def test_get_client_ip_skips_two_trusted_proxy_hops():
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="10.0.0.2",
        HTTP_X_FORWARDED_FOR="198.51.100.10, 203.0.113.5",
    )

    assert get_client_ip(request) == "198.51.100.10"


@override_settings(TRUSTED_PROXY_COUNT=1)
def test_get_client_ip_ignores_malformed_forwarded_values():
    malformed_candidate = RequestFactory().get(
        "/",
        REMOTE_ADDR="203.0.113.7",
        HTTP_X_FORWARDED_FOR="not-an-ip",
    )
    malformed_proxy = RequestFactory().get(
        "/",
        REMOTE_ADDR="203.0.113.7",
        HTTP_X_FORWARDED_FOR="198.51.100.10, not-an-ip",
    )
    missing_header = RequestFactory().get("/", REMOTE_ADDR="203.0.113.7")

    assert get_client_ip(malformed_candidate) == "203.0.113.7"
    assert get_client_ip(malformed_proxy) == "203.0.113.7"
    assert get_client_ip(missing_header) == "203.0.113.7"


@override_settings(TRUSTED_PROXY_COUNT=2)
def test_get_client_ip_requires_enough_forwarded_entries():
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="203.0.113.7",
        HTTP_X_FORWARDED_FOR="198.51.100.10",
    )

    assert get_client_ip(request) == "203.0.113.7"


@override_settings(TRUSTED_PROXY_COUNT=1)
def test_get_client_ip_normalizes_ipv6_addresses():
    request = RequestFactory().get(
        "/",
        REMOTE_ADDR="10.0.0.2",
        HTTP_X_FORWARDED_FOR="2001:0db8:0000:0000:0000:0000:0000:0001",
    )

    assert get_client_ip(request) == "2001:db8::1"


def test_get_client_ip_falls_back_safely_when_remote_addr_missing():
    request = RequestFactory().get("/", REMOTE_ADDR="")

    assert get_client_ip(request) == "unknown"


def test_get_client_ip_hash_does_not_expose_raw_ip():
    request = RequestFactory().get("/", REMOTE_ADDR="198.51.100.23")

    digest = get_client_ip_hash(request)

    assert digest == hash_rate_limit_key("ip", "198.51.100.23")
    assert "198.51.100.23" not in digest


def test_guest_session_key_hash_does_not_expose_raw_token():
    digest = guest_session_key_hash("raw-guest-token")

    assert digest == hash_rate_limit_key("guest-session", "raw-guest-token")
    assert "raw-guest-token" not in digest


def test_consume_limit_allows_until_limit_then_denies_with_retry_after():
    now = datetime(2026, 1, 1, 12, 0, 5, tzinfo=UTC)
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")

    decisions = [
        consume_limit("test-scope", key_hash, limit=3, window_seconds=600, now=now)
        for _ in range(5)
    ]

    assert [decision.allowed for decision in decisions] == [True, True, True, False, False]
    assert [decision.remaining for decision in decisions] == [2, 1, 0, 0, 0]
    assert [decision.retry_after for decision in decisions] == [0, 0, 0, 595, 595]
    assert all(decision.scope == "test-scope" for decision in decisions)
    bucket = RateLimitBucket.objects.get()
    assert bucket.count == 5
    assert bucket.window_start == datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert bucket.expires_at == datetime(2026, 1, 1, 12, 10, 0, tzinfo=UTC)


def test_fixed_window_keeps_bucket_within_window_and_resets_on_next_window():
    start = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")

    first = consume_limit("test-scope", key_hash, limit=1, window_seconds=600, now=start)
    same_window = consume_limit(
        "test-scope",
        key_hash,
        limit=1,
        window_seconds=600,
        now=start + timedelta(minutes=9, seconds=59),
    )
    next_window = consume_limit(
        "test-scope",
        key_hash,
        limit=1,
        window_seconds=600,
        now=start + timedelta(minutes=10),
    )

    assert first.allowed is True
    assert same_window.allowed is False
    assert next_window.allowed is True
    assert RateLimitBucket.objects.count() == 2


def test_consume_limit_separates_scopes_and_keys():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    key_a = hash_rate_limit_key("ip", "203.0.113.10")
    key_b = hash_rate_limit_key("ip", "203.0.113.11")

    consume_limit("scope-a", key_a, limit=1, window_seconds=600, now=now)
    other_scope = consume_limit("scope-b", key_a, limit=1, window_seconds=600, now=now)
    other_key = consume_limit("scope-a", key_b, limit=1, window_seconds=600, now=now)

    assert other_scope.allowed is True
    assert other_key.allowed is True
    assert RateLimitBucket.objects.count() == 3


@pytest.mark.parametrize(
    ("limit", "window_seconds"),
    [(0, 600), (-1, 600), (1, 0), (1, -5)],
)
def test_consume_limit_rejects_non_positive_limits_or_windows(limit, window_seconds):
    with pytest.raises(ValueError):
        consume_limit(
            "test-scope",
            hash_rate_limit_key("ip", "203.0.113.10"),
            limit=limit,
            window_seconds=window_seconds,
        )


def test_consume_limit_rejects_empty_scope_or_key():
    with pytest.raises(ValueError):
        consume_limit("", "key", limit=1, window_seconds=60)
    with pytest.raises(ValueError):
        consume_limit("scope", "", limit=1, window_seconds=60)


def test_consume_limits_returns_first_denial_and_does_not_consume_later_rules():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")
    rules = (
        LimitRule("first", key_hash, 2, 3600),
        LimitRule("second", key_hash, 1, 3600),
    )

    assert consume_limits(rules, now=now).allowed is True
    second_decision = consume_limits(rules, now=now)
    third_decision = consume_limits(rules, now=now)

    assert second_decision.allowed is False
    assert second_decision.scope == "second"
    assert third_decision.allowed is False
    assert third_decision.scope == "first"
    assert RateLimitBucket.objects.get(scope="first").count == 3
    assert RateLimitBucket.objects.get(scope="second").count == 2


def test_consume_limits_requires_at_least_one_rule():
    with pytest.raises(ValueError):
        consume_limits(())


def test_rate_limit_buckets_store_hashed_keys_not_raw_ips():
    request = RequestFactory().get("/", REMOTE_ADDR="198.51.100.44")
    ip_hash = get_client_ip_hash(request)
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

    consume_limits(guest_creation_ip_rules(ip_hash), now=now)

    buckets = list(RateLimitBucket.objects.all())
    assert len(buckets) == 2
    for bucket in buckets:
        assert bucket.key_hash == ip_hash
        assert "198.51.100.44" not in bucket.key_hash
        assert bucket.count == 1


def test_delete_expired_buckets_only_removes_ended_windows():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")
    consume_limit("hourly", key_hash, limit=5, window_seconds=3600, now=now)
    consume_limit("short", key_hash, limit=5, window_seconds=60, now=now)
    later = datetime(2026, 1, 1, 13, 0, 0, tzinfo=UTC)

    deleted = delete_expired_buckets(now=later)

    assert deleted == 2
    assert RateLimitBucket.objects.count() == 0


def test_delete_expired_buckets_keeps_active_and_boundary_buckets():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")
    consume_limit("hourly", key_hash, limit=5, window_seconds=3600, now=now)
    boundary = datetime(2026, 1, 1, 13, 0, 0, tzinfo=UTC)

    assert delete_expired_buckets(now=boundary) == 1
    assert RateLimitBucket.objects.count() == 0
    consume_limit("hourly", key_hash, limit=5, window_seconds=3600, now=now)
    assert delete_expired_buckets(now=now + timedelta(minutes=30)) == 0
    assert RateLimitBucket.objects.count() == 1


def test_bucket_unique_constraint_prevents_duplicate_window_rows():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")
    consume_limit("hourly", key_hash, limit=5, window_seconds=3600, now=now)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            RateLimitBucket.objects.create(
                scope="hourly",
                key_hash=key_hash,
                window_start=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
                count=1,
                expires_at=datetime(2026, 1, 1, 13, 0, 0, tzinfo=UTC),
            )


def test_configured_rules_use_expected_limits_and_scopes(settings):
    settings.GUEST_CREATE_SESSION_LIMIT = 4
    settings.GUEST_CREATE_SESSION_WINDOW_SECONDS = 300
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 12
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 44
    settings.GUEST_MUTATION_HOURLY_LIMIT = 9
    settings.GUEST_CLAIM_HOURLY_LIMIT = 3
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")

    ip_rules = guest_creation_ip_rules(key_hash)
    session_rules = guest_creation_session_rules(key_hash)
    mutation_rules = guest_mutation_rules(key_hash)
    claim_rules = guest_claim_rules(key_hash)

    assert ip_rules == (
        LimitRule(GUEST_CREATE_IP_HOURLY_SCOPE, key_hash, 12, 3600),
        LimitRule(GUEST_CREATE_IP_DAILY_SCOPE, key_hash, 44, 86400),
    )
    assert session_rules == (LimitRule(GUEST_CREATE_SESSION_SCOPE, key_hash, 4, 300),)
    assert mutation_rules == (LimitRule(GUEST_MUTATION_HOURLY_SCOPE, key_hash, 9, 3600),)
    assert claim_rules == (LimitRule(GUEST_CLAIM_HOURLY_SCOPE, key_hash, 3, 3600),)


def test_default_configured_rules_match_approved_limits():
    key_hash = hash_rate_limit_key("ip", "203.0.113.10")

    ip_rules = guest_creation_ip_rules(key_hash)
    session_rules = guest_creation_session_rules(key_hash)
    mutation_rules = guest_mutation_rules(key_hash)
    claim_rules = guest_claim_rules(key_hash)

    assert [(rule.limit, rule.window_seconds) for rule in ip_rules] == [
        (20, 3600),
        (50, 86400),
    ]
    assert [(rule.limit, rule.window_seconds) for rule in session_rules] == [(5, 600)]
    assert [(rule.limit, rule.window_seconds) for rule in mutation_rules] == [(30, 3600)]
    assert [(rule.limit, rule.window_seconds) for rule in claim_rules] == [(10, 3600)]


def test_rate_limit_bucket_string_is_descriptive():
    now = timezone.now()
    bucket = RateLimitBucket.objects.create(
        scope="scope",
        key_hash="a" * 64,
        window_start=now,
        count=1,
        expires_at=now + timedelta(hours=1),
    )

    assert str(bucket).startswith("scope bucket ending ")
