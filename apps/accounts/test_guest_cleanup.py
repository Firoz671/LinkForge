"""Tests for expired guest data cleanup and its management command."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.cleanup import GuestCleanupResult, cleanup_expired_guest_data
from apps.accounts.guest import (
    GUEST_TOKEN_SESSION_KEY,
    create_guest_identity,
    hash_guest_token,
    is_guest_shadow_user,
)
from apps.accounts.models import GuestProfile, RateLimitBucket
from apps.shortener.models import Click, ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Quartz-Meadow-58-Lantern"


def create_guest(*, code="Guest01", destination="https://example.com/guest", expired=True):
    profile, raw_token = create_guest_identity()
    if expired:
        profile.expires_at = timezone.now() - timedelta(days=1)
        profile.save(update_fields=["expires_at"])
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code=code,
        destination_url=destination,
    )
    return profile, raw_token, link


def create_bucket(*, scope="guest_create_ip_hourly", expired=True, count=1):
    now = timezone.now()
    expires_at = now - timedelta(minutes=1) if expired else now + timedelta(hours=1)
    return RateLimitBucket.objects.create(
        scope=scope,
        key_hash=hash_guest_token(f"{scope}-{count}"),
        window_start=now - timedelta(hours=1),
        count=count,
        expires_at=expires_at,
    )


def test_is_guest_shadow_user_matches_internal_placeholder_only():
    profile, _ = create_guest_identity()
    registered = User.objects.create_user(
        username="alice",
        email="alice@example.com",
        password=PASSWORD,
    )

    assert is_guest_shadow_user(profile.user) is True
    assert is_guest_shadow_user(registered) is False


def test_cleanup_deletes_expired_empty_profile_and_shadow_user_but_keeps_active():
    expired_profile, expired_token = create_guest_identity()
    expired_profile.expires_at = timezone.now() - timedelta(seconds=1)
    expired_profile.save(update_fields=["expires_at"])
    active_profile, active_token = create_guest_identity()
    active_profile.last_seen_at = timezone.now()
    active_profile.expires_at = timezone.now() + timedelta(days=30)
    active_profile.save(update_fields=["last_seen_at", "expires_at"])

    result = cleanup_expired_guest_data()

    assert result == GuestCleanupResult(
        expired_profiles=1,
        empty_shadow_users=1,
        rate_limit_buckets=0,
    )
    assert not GuestProfile.objects.filter(pk=expired_profile.pk).exists()
    assert not User.objects.filter(pk=expired_profile.user_id).exists()
    assert GuestProfile.objects.filter(pk=active_profile.pk).exists()
    assert User.objects.filter(pk=active_profile.user_id).exists()
    assert expired_token
    assert active_token


def test_cleanup_treats_exact_expiry_moment_as_expired():
    profile, _ = create_guest_identity()
    boundary = profile.expires_at
    profile.expires_at = boundary
    profile.save(update_fields=["expires_at"])

    result = cleanup_expired_guest_data(now=boundary)

    assert result.expired_profiles == 1
    assert result.empty_shadow_users == 1
    assert not GuestProfile.objects.filter(pk=profile.pk).exists()
    assert not User.objects.filter(pk=profile.user_id).exists()


def test_cleanup_keeps_active_profile_and_its_links_and_shadow_user():
    profile, _, link = create_guest(expired=False)
    link.record_click()
    active_expires_at = profile.expires_at

    result = cleanup_expired_guest_data()

    profile.refresh_from_db()
    link.refresh_from_db()
    assert result == GuestCleanupResult(0, 0, 0)
    assert profile.expires_at == active_expires_at
    assert User.objects.filter(pk=profile.user_id).exists()
    assert link.owner_id == profile.user_id
    assert link.clicks.count() == 1


def test_cleanup_deletes_expired_profile_but_preserves_links_clicks_and_redirects():
    profile, raw_token, link = create_guest(
        code="KeepL01",
        destination="https://example.com/keep-me",
    )
    link.record_click()
    link.record_click()
    original_clicks = sorted(link.clicks.values_list("pk", "clicked_at"))
    shadow_user_id = profile.user_id

    result = cleanup_expired_guest_data()

    link.refresh_from_db()
    assert result == GuestCleanupResult(
        expired_profiles=1,
        empty_shadow_users=0,
        rate_limit_buckets=0,
    )
    assert not GuestProfile.objects.filter(pk=profile.pk).exists()
    assert User.objects.filter(pk=shadow_user_id).exists()
    assert ShortURL.objects.filter(pk=link.pk, owner_id=shadow_user_id).exists()
    assert link.click_count == 2
    assert sorted(link.clicks.values_list("pk", "clicked_at")) == original_clicks
    assert Click.objects.count() == 2
    assert GuestProfile.objects.count() == 0

    redirect = Client().get(reverse("shortener:redirect", args=[link.short_code]))
    link.refresh_from_db()
    assert redirect.status_code == 302
    assert redirect["Location"] == "https://example.com/keep-me"
    assert link.click_count == 3
    assert link.clicks.count() == 3
    assert raw_token


def test_old_guest_session_cannot_manage_expired_cleaned_links():
    # Create a real guest through the public flow so the raw token is bound to
    # the server-side session, then expire and clean it up.
    guest_client = Client()
    raw_token = _create_session_guest_with_link(
        guest_client,
        code="OldG002",
        destination="https://example.com/old-guest",
    )
    guest_profile = GuestProfile.objects.get(token_hash=hash_guest_token(raw_token))
    guest_link = ShortURL.objects.get(short_code="OldG002")
    guest_profile.expires_at = timezone.now() - timedelta(seconds=1)
    guest_profile.save(update_fields=["expires_at"])

    cleanup_expired_guest_data()

    assert not GuestProfile.objects.filter(pk=guest_profile.pk).exists()
    assert ShortURL.objects.filter(pk=guest_link.pk).exists()
    for url in (
        reverse("shortener:list"),
        reverse("shortener:analytics", args=[guest_link.pk]),
    ):
        response = guest_client.get(url)
        assert response.status_code == 302
        assert response["Location"].startswith("/accounts/login/")
    assert GUEST_TOKEN_SESSION_KEY not in guest_client.session
    redirect = Client().get(reverse("shortener:redirect", args=[guest_link.short_code]))
    assert redirect.status_code == 302
    assert redirect["Location"] == "https://example.com/old-guest"


def _create_session_guest_with_link(client, *, code, destination):
    with patch("apps.shortener.models.generate_short_code", return_value=code):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": destination},
        )
    assert response.status_code == 302
    return client.session[GUEST_TOKEN_SESSION_KEY]


def test_preserved_non_empty_shadow_user_stays_hidden_from_admin(client):
    profile, _, link = create_guest(code="AdminG1")
    admin_user = User.objects.create_superuser(
        username="admin",
        email="admin@example.com",
        password="Admin-Password-58",
    )
    client.force_login(admin_user)

    result = cleanup_expired_guest_data()

    assert result.expired_profiles == 1
    assert result.empty_shadow_users == 0
    assert User.objects.filter(pk=profile.user_id).exists()
    assert ShortURL.objects.filter(pk=link.pk, owner_id=profile.user_id).exists()
    response = client.get(reverse("admin:auth_user_changelist"))
    content = response.content.decode()
    assert response.status_code == 200
    assert "admin" in content
    assert profile.user.username not in content


def test_cleanup_never_deletes_registered_users_or_their_links():
    registered = User.objects.create_user(
        username="alice",
        email="alice@example.com",
        password=PASSWORD,
    )
    inactive = User.objects.create_user(
        username="inactive_user",
        email="inactive@example.com",
        password=PASSWORD,
        is_active=False,
    )
    lookalike = User.objects.create_user(
        username="guest_lookalike",
        email="",
        password=PASSWORD,
        is_active=False,
    )
    link = ShortURL.objects.create(
        owner=registered,
        short_code="RegL001",
        destination_url="https://example.com/registered",
    )
    link.record_click()

    result = cleanup_expired_guest_data()

    assert result == GuestCleanupResult(0, 0, 0)
    assert User.objects.filter(pk=registered.pk).exists()
    assert User.objects.filter(pk=inactive.pk).exists()
    assert User.objects.filter(pk=lookalike.pk).exists()
    assert ShortURL.objects.filter(pk=link.pk, owner=registered).exists()
    assert link.clicks.count() == 1
    assert is_guest_shadow_user(lookalike) is False


def test_cleanup_keeps_shadow_user_candidate_with_usable_password():
    profile, _ = create_guest_identity()
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])
    profile.user.set_password(PASSWORD)
    profile.user.save(update_fields=["password"])

    result = cleanup_expired_guest_data()

    assert result.expired_profiles == 1
    assert result.empty_shadow_users == 0
    assert not GuestProfile.objects.filter(pk=profile.pk).exists()
    assert User.objects.filter(pk=profile.user_id).exists()


def test_cleanup_only_removes_expired_rate_limit_buckets():
    expired = create_bucket(scope="expired-scope", expired=True, count=1)
    active = create_bucket(scope="active-scope", expired=False, count=2)
    now = timezone.now()
    boundary = RateLimitBucket.objects.create(
        scope="boundary-scope",
        key_hash=hash_guest_token("boundary"),
        window_start=now - timedelta(hours=1),
        count=3,
        expires_at=now,
    )

    result = cleanup_expired_guest_data(now=now)

    assert result.rate_limit_buckets == 2
    assert not RateLimitBucket.objects.filter(pk=expired.pk).exists()
    assert not RateLimitBucket.objects.filter(pk=boundary.pk).exists()
    assert RateLimitBucket.objects.filter(pk=active.pk).exists()


def test_cleanup_command_reports_counts_and_never_prints_tokens():
    profile, raw_token, link = create_guest(code="CmdG001")
    link.record_click()
    create_bucket()

    out = StringIO()
    call_command("cleanup_guest_data", stdout=out)
    output = out.getvalue()

    assert "Removed 1 expired guest profile" in output
    assert "0 empty shadow users" in output
    assert "1 expired rate-limit bucket" in output
    assert raw_token not in output
    assert profile.token_hash not in output
    assert profile.user.username not in output
    assert not GuestProfile.objects.filter(pk=profile.pk).exists()
    assert User.objects.filter(pk=profile.user_id).exists()
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert RateLimitBucket.objects.count() == 0


def test_cleanup_guests_alias_uses_same_command():
    profile, _ = create_guest_identity()
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])

    out = StringIO()
    call_command("cleanup_guests", stdout=out)

    assert "Removed 1 expired guest profile" in out.getvalue()
    assert not User.objects.filter(pk=profile.user_id).exists()


def test_cleanup_dry_run_reports_expected_counts_without_mutating():
    profile, _, link = create_guest(code="DryG001")
    empty_profile, _ = create_guest_identity()
    empty_profile.expires_at = timezone.now() - timedelta(seconds=1)
    empty_profile.save(update_fields=["expires_at"])
    active_profile, _ = create_guest_identity()
    bucket = create_bucket(expired=True)

    out = StringIO()
    call_command("cleanup_guest_data", "--dry-run", stdout=out)
    output = out.getvalue()

    assert "Would remove 2 expired guest profiles" in output
    assert "1 empty shadow user" in output
    assert "1 expired rate-limit bucket" in output
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert GuestProfile.objects.filter(pk=empty_profile.pk).exists()
    assert GuestProfile.objects.filter(pk=active_profile.pk).exists()
    assert User.objects.filter(pk=empty_profile.user_id).exists()
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert RateLimitBucket.objects.filter(pk=bucket.pk).exists()


def test_cleanup_command_is_idempotent_and_reports_zeroes():
    create_guest_identity()
    out = StringIO()

    call_command("cleanup_guest_data", stdout=out)
    first = out.getvalue()
    out.seek(0)
    out.truncate(0)
    call_command("cleanup_guest_data", stdout=out)
    second = out.getvalue()

    assert "Removed 0 expired guest profiles" in first
    assert "Removed 0 expired guest profiles" in second
    assert (
        "Removed 0 expired guest profiles, 0 empty shadow users, and 0 expired rate-limit buckets."
    ) in second


def test_cleanup_rolls_back_all_deletions_when_bucket_cleanup_fails():
    profile, raw_token, link = create_guest(code="Roll001")
    link.record_click()
    bucket = create_bucket()
    shadow_user_id = profile.user_id

    with patch(
        "apps.accounts.cleanup.delete_expired_buckets",
        side_effect=RuntimeError("bucket cleanup failed"),
    ):
        with pytest.raises(RuntimeError, match="bucket cleanup failed"):
            cleanup_expired_guest_data()

    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert profile.token_hash == hash_guest_token(raw_token)
    assert User.objects.filter(pk=shadow_user_id).exists()
    assert ShortURL.objects.filter(pk=link.pk, owner_id=shadow_user_id).exists()
    assert link.clicks.count() == 1
    assert RateLimitBucket.objects.filter(pk=bucket.pk).exists()


def test_cleanup_command_propagates_failure_and_rolls_back(capsys):
    profile, _, link = create_guest(code="Roll002")

    with patch(
        "apps.accounts.cleanup.delete_expired_buckets",
        side_effect=RuntimeError("bucket cleanup failed"),
    ):
        with pytest.raises(RuntimeError, match="bucket cleanup failed"):
            call_command("cleanup_guest_data")

    captured = capsys.readouterr()
    assert "Removed" not in captured.out
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert User.objects.filter(pk=profile.user_id).exists()
    assert ShortURL.objects.filter(pk=link.pk).exists()
