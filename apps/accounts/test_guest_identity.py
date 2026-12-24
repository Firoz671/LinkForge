"""Tests for guest identity foundations."""

import hashlib
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.guest import (
    GUEST_SHADOW_USERNAME_PREFIX,
    GUEST_TOKEN_SESSION_KEY,
    bind_guest_session,
    clear_guest_session,
    create_guest_identity,
    generate_guest_token,
    get_session_guest,
    guest_ttl_seconds,
    hash_guest_token,
    refresh_guest_session,
)
from apps.accounts.models import GuestProfile

pytestmark = pytest.mark.django_db

User = get_user_model()


def attach_session(request, client):
    request.session = client.session
    return request


def test_generate_guest_token_uses_secure_random_urlsafe_bytes():
    with patch("apps.accounts.guest.secrets.token_urlsafe", return_value="token") as token_urlsafe:
        assert generate_guest_token() == "token"

    token_urlsafe.assert_called_once_with(32)


def test_generate_guest_token_is_unique_and_url_safe():
    tokens = {generate_guest_token() for _ in range(100)}

    assert len(tokens) == 100
    for token in tokens:
        assert isinstance(token, str)
        assert len(token) >= 40
        assert "=" not in token


def test_hash_guest_token_returns_sha256_hex_digest():
    raw_token = "a-raw-guest-token"

    digest = hash_guest_token(raw_token)

    assert digest == hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    assert len(digest) == 64
    assert raw_token not in digest


@pytest.mark.parametrize("value", [None, 123, b"bytes"])
def test_hash_guest_token_rejects_non_strings(value):
    with pytest.raises(TypeError):
        hash_guest_token(value)


def test_create_guest_identity_creates_inactive_shadow_user_and_hashed_profile():
    now = timezone.now()

    profile, raw_token = create_guest_identity(now=now)

    profile.refresh_from_db()
    user = profile.user
    assert user.username.startswith(GUEST_SHADOW_USERNAME_PREFIX)
    assert user.email == ""
    assert user.is_active is False
    assert user.is_staff is False
    assert user.is_superuser is False
    assert user.has_usable_password() is False
    assert profile.token_hash == hash_guest_token(raw_token)
    assert raw_token != profile.token_hash
    assert raw_token not in profile.token_hash
    assert profile.expires_at == now + timedelta(days=30)
    assert str(profile) == f"Guest profile {profile.pk}"


def test_create_guest_identity_uses_configured_ttl(settings):
    settings.GUEST_SESSION_TTL_DAYS = 7
    now = timezone.now()

    profile, _ = create_guest_identity(now=now)

    assert profile.expires_at == now + timedelta(days=7)
    assert guest_ttl_seconds() == 7 * 24 * 60 * 60


def test_create_guest_identity_retries_when_generated_token_collides():
    now = timezone.now()
    first_profile, first_token = create_guest_identity(now=now)

    with patch(
        "apps.accounts.guest.generate_guest_token",
        side_effect=[first_token, "fresh-guest-token"],
    ):
        profile, raw_token = create_guest_identity(now=now)

    assert raw_token == "fresh-guest-token"
    assert profile.pk != first_profile.pk
    assert profile.token_hash == hash_guest_token("fresh-guest-token")
    assert first_profile.user.pk != profile.user.pk


def test_create_guest_identity_raises_after_repeated_token_collisions():
    now = timezone.now()
    _, existing_token = create_guest_identity(now=now)

    with patch("apps.accounts.guest.generate_guest_token", return_value=existing_token):
        with pytest.raises(IntegrityError):
            create_guest_identity(now=now)

    assert GuestProfile.objects.count() == 1
    assert User.objects.count() == 1


def test_create_guest_identity_retries_when_generated_username_collides():
    existing_user = User.objects.create_user(username="guest_fixed", email="")

    with patch("apps.accounts.guest.secrets.token_hex", side_effect=["fixed", "fresh"]):
        with patch(
            "apps.accounts.guest.secrets.token_urlsafe",
            side_effect=["token-one", "token-two"],
        ):
            profile, raw_token = create_guest_identity()

    assert raw_token == "token-two"
    assert profile.user.pk != existing_user.pk
    assert GuestProfile.objects.filter(user=existing_user).count() == 0


def test_bind_guest_session_stores_only_raw_token_in_session_and_sets_expiry(client):
    request = attach_session(RequestFactory().get("/"), client)
    profile, raw_token = create_guest_identity()
    now = timezone.now()

    bind_guest_session(request, profile, raw_token, now=now)

    assert request.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert hash_guest_token(raw_token) not in str(dict(request.session))
    assert request.session.get_expiry_age() > 29 * 24 * 60 * 60


def test_bind_guest_session_respects_configured_ttl(client, settings):
    settings.GUEST_SESSION_TTL_DAYS = 7
    request = attach_session(RequestFactory().get("/"), client)
    profile, raw_token = create_guest_identity()
    now = timezone.now()

    bind_guest_session(request, profile, raw_token, now=now)

    assert request.session.get_expiry_age() <= 7 * 24 * 60 * 60
    assert request.session.get_expiry_age() > 6 * 24 * 60 * 60


def test_get_session_guest_resolves_active_profile_from_hashed_token(client):
    request = attach_session(RequestFactory().get("/"), client)
    profile, raw_token = create_guest_identity()
    bind_guest_session(request, profile, raw_token)

    resolved = get_session_guest(request)

    assert resolved == profile
    assert resolved.user == profile.user


def test_get_session_guest_returns_none_without_session_token(client):
    request = attach_session(RequestFactory().get("/"), client)

    assert get_session_guest(request) is None
    assert GUEST_TOKEN_SESSION_KEY not in request.session


@pytest.mark.parametrize("raw_token", ["unknown-token", "", 123, None])
def test_get_session_guest_removes_invalid_tokens(client, raw_token):
    request = attach_session(RequestFactory().get("/"), client)
    request.session[GUEST_TOKEN_SESSION_KEY] = raw_token

    assert get_session_guest(request) is None
    assert GUEST_TOKEN_SESSION_KEY not in request.session


def test_get_session_guest_removes_expired_token_without_deleting_profile(client):
    request = attach_session(RequestFactory().get("/"), client)
    now = timezone.now()
    profile, raw_token = create_guest_identity(now=now)
    bind_guest_session(request, profile, raw_token, now=now)

    resolved = get_session_guest(request, now=now + timedelta(days=31))

    assert resolved is None
    assert GUEST_TOKEN_SESSION_KEY not in request.session
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert profile.is_expired(now=now + timedelta(days=31)) is True


def test_get_session_guest_accepts_profile_at_exact_expiry_boundary_as_expired(client):
    request = attach_session(RequestFactory().get("/"), client)
    now = timezone.now()
    profile, raw_token = create_guest_identity(now=now)
    bind_guest_session(request, profile, raw_token, now=now)

    assert get_session_guest(request, now=profile.expires_at) is None
    assert profile.is_expired(now=profile.expires_at) is True


def test_session_cycle_preserves_guest_token(client):
    request = attach_session(RequestFactory().get("/"), client)
    profile, raw_token = create_guest_identity()
    bind_guest_session(request, profile, raw_token)
    old_session_key = request.session.session_key

    request.session.cycle_key()

    assert request.session.session_key != old_session_key
    assert get_session_guest(request) == profile


def test_clear_guest_session_removes_token(client):
    request = attach_session(RequestFactory().get("/"), client)
    profile, raw_token = create_guest_identity()
    bind_guest_session(request, profile, raw_token)

    clear_guest_session(request)
    clear_guest_session(request)

    assert GUEST_TOKEN_SESSION_KEY not in request.session
    assert get_session_guest(request) is None


def test_refresh_guest_session_extends_profile_and_session(client):
    request = attach_session(RequestFactory().get("/"), client)
    now = timezone.now()
    profile, raw_token = create_guest_identity(now=now)
    bind_guest_session(request, profile, raw_token, now=now)
    later = now + timedelta(days=10)

    refreshed = refresh_guest_session(request, profile, now=later)

    refreshed.refresh_from_db()
    assert refreshed.expires_at == later + timedelta(days=30)
    assert refreshed.last_seen_at == later
    assert request.session.get_expiry_age() > 29 * 24 * 60 * 60


def test_homepage_does_not_create_guest_identity_lazily(client):
    response = client.get(reverse("home"))

    assert response.status_code == 200
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0


def test_admin_hides_guest_shadow_users_from_user_admin_and_hides_token_hashes(
    client,
):
    admin_user = User.objects.create_superuser(
        username="admin",
        email="admin@example.com",
        password="Admin-Password-58",
    )
    profile, raw_token = create_guest_identity()
    client.force_login(admin_user)

    user_list = client.get(reverse("admin:auth_user_changelist"))
    profile_list = client.get(reverse("admin:accounts_guestprofile_changelist"))
    profile_detail = client.get(reverse("admin:accounts_guestprofile_change", args=[profile.pk]))

    assert user_list.status_code == 200
    assert "admin" in user_list.content.decode()
    assert profile.user.username not in user_list.content.decode()
    for response in (profile_list, profile_detail):
        assert response.status_code == 200
        content = response.content.decode()
        assert raw_token not in content
        assert profile.token_hash not in content
    assert "Expired" in profile_list.content.decode()


def test_guest_profile_admin_is_read_only_and_excludes_token_hash():
    from django.contrib import admin

    from apps.accounts.admin import GuestProfileAdmin

    model_admin = GuestProfileAdmin(GuestProfile, admin.site)
    request = RequestFactory().get("/admin/accounts/guestprofile/")

    assert model_admin.has_add_permission(request) is False
    assert model_admin.has_change_permission(request) is False
    assert model_admin.has_delete_permission(request) is False
    assert "token_hash" not in model_admin.fields
    assert "token_hash" not in model_admin.list_display


def test_guest_identity_uses_separate_users_for_separate_guests():
    first_profile, first_token = create_guest_identity()
    second_profile, second_token = create_guest_identity()

    assert first_profile.user_id != second_profile.user_id
    assert first_profile.token_hash != second_profile.token_hash
    assert first_token != second_token
    assert User.objects.count() == 2
    assert User.objects.filter(is_active=True).count() == 0
