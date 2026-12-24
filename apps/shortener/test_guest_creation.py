"""Tests for guest owner resolution and anonymous link creation."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import get_messages
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.guest import GUEST_TOKEN_SESSION_KEY, hash_guest_token
from apps.accounts.models import GuestProfile, RateLimitBucket
from apps.shortener.forms import GuestShortURLForm, ShortURLForm
from apps.shortener.models import ShortURL
from apps.shortener.services import GuestLimitError, resolve_link_owner

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Quartz-Meadow-58-Lantern"


def create_user(username="alice", email="alice@example.com"):
    return User.objects.create_user(
        username=username,
        email=email,
        password=PASSWORD,
    )


def attach_request(client, destination="/links/new/"):
    request = RequestFactory().get(destination)
    request.session = client.session
    return request


def post_create(client, destination="https://example.com/guest-link", **extra):
    data = {"destination_url": destination}
    data.update(extra)
    return client.post(reverse("shortener:create"), data)


# Guest form validation


def test_guest_form_only_exposes_destination_url_and_uses_public_help_text():
    form = GuestShortURLForm()

    assert list(form.fields) == ["destination_url"]
    assert "public address" in form.fields["destination_url"].help_text


@pytest.mark.parametrize(
    "destination",
    [
        "http://127.0.0.1/",
        "http://localhost/",
        "http://printer.local/",
        "http://169.254.169.254/latest/meta-data/",
        "https://[::ffff:127.0.0.1]/",
    ],
)
def test_guest_form_rejects_non_public_destinations(destination):
    form = GuestShortURLForm({"destination_url": destination})

    assert form.is_valid() is False
    assert "destination_url" in form.errors
    assert "public hostname or IP address" in form.errors["destination_url"][0]


def test_registered_form_still_accepts_private_destinations():
    form = ShortURLForm({"destination_url": "http://127.0.0.1/internal"})

    assert form.is_valid() is True
    assert form.cleaned_data["destination_url"] == "http://127.0.0.1/internal"


# Owner resolution


def test_resolve_owner_returns_registered_user_for_authenticated_request():
    user = create_user()
    client = Client()
    request = attach_request(client)
    request.user = user

    owner = resolve_link_owner(request)

    assert owner.user == user
    assert owner.is_guest is False
    assert owner.profile is None
    assert owner.raw_token is None


def test_resolve_owner_prefers_authenticated_user_over_guest_session(client):
    guest_response = post_create(client)
    assert guest_response.status_code == 302
    guest_profile = GuestProfile.objects.get()
    registered_user = create_user()
    request = attach_request(client, "/links/")
    request.user = registered_user

    owner = resolve_link_owner(request)

    assert owner.user == registered_user
    assert owner.is_guest is False
    assert GUEST_TOKEN_SESSION_KEY in request.session
    assert guest_profile.user != owner.user


def test_resolve_owner_returns_none_without_session_token(client):
    request = attach_request(client)
    request.user = AnonymousUser()

    assert resolve_link_owner(request) is None


def test_resolve_owner_resolves_session_bound_guest(client):
    post_create(client)
    profile = GuestProfile.objects.get()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    request = attach_request(client)
    request.user = AnonymousUser()

    owner = resolve_link_owner(request)

    assert owner.user == profile.user
    assert owner.user.is_active is False
    assert owner.user.has_usable_password() is False
    assert owner.is_guest is True
    assert owner.profile == profile
    assert owner.raw_token == raw_token


def test_resolve_owner_clears_invalid_guest_token(client):
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = "unknown-token"
    session.save()
    request = attach_request(client)
    request.user = AnonymousUser()

    assert resolve_link_owner(request) is None
    assert GUEST_TOKEN_SESSION_KEY not in request.session


def test_resolve_owner_clears_expired_guest_token(client):
    post_create(client)
    profile = GuestProfile.objects.get()
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])
    request = attach_request(client)
    request.user = AnonymousUser()

    assert resolve_link_owner(request) is None
    assert GUEST_TOKEN_SESSION_KEY not in request.session


# Anonymous creation


def test_anonymous_get_create_page_renders_form_without_creating_guest(client):
    response = client.get(reverse("shortener:create"))
    content = response.content.decode()

    assert response.status_code == 200
    assert isinstance(response.context["form"], GuestShortURLForm)
    assert 'action="/links/new/"' in content
    assert 'name="destination_url"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert "public address" in content
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert ShortURL.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0


def test_anonymous_creation_creates_shadow_guest_link_and_binds_session(client, caplog):
    response = post_create(client, "https://example.com/guest-destination")

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    link = ShortURL.objects.get()
    profile = GuestProfile.objects.get()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    assert link.owner == profile.user
    assert link.owner.is_active is False
    assert link.owner.has_usable_password() is False
    assert link.destination_url == "https://example.com/guest-destination"
    assert profile.token_hash == hash_guest_token(raw_token)
    assert raw_token != profile.token_hash
    assert profile.expires_at > timezone.now() + timedelta(days=29)
    assert client.session.get_expiry_age() > 29 * 24 * 60 * 60
    assert raw_token not in response.content.decode()
    assert raw_token not in caplog.text
    assert raw_token not in str(list(get_messages(response.wsgi_request)))
    for bucket in RateLimitBucket.objects.all():
        assert raw_token not in bucket.key_hash


def test_anonymous_creation_shows_short_url_message_and_redirects_to_library(client):
    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": "https://example.com/guest-link"},
            follow=True,
        )
    content = response.content.decode()

    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert "Short link created: http://testserver/Guest01" in content
    assert "http://testserver/Guest01" in content


@pytest.mark.parametrize(
    "destination",
    [
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://localhost/",
        "http://printer.local/",
        "https://[::ffff:192.168.1.5]/",
        "http://intranet/",
    ],
)
def test_anonymous_creation_rejects_non_public_destinations_without_side_effects(
    client, destination
):
    response = post_create(client, destination)
    content = response.content.decode()

    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert content
    assert ShortURL.objects.count() == 0
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0
    assert GUEST_TOKEN_SESSION_KEY not in client.session


def test_anonymous_creation_rejects_existing_invalid_urls_without_creating_guest(client):
    response = post_create(client, "ftp://example.com/file")

    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0


def test_anonymous_second_creation_reuses_same_guest_identity(client):
    with patch(
        "apps.shortener.models.generate_short_code",
        side_effect=["Guest01", "Guest02"],
    ):
        first = post_create(client, "https://example.com/first")
        first_token = client.session[GUEST_TOKEN_SESSION_KEY]
        second = post_create(client, "https://example.com/second")

    assert first.status_code == 302
    assert second.status_code == 302
    assert GuestProfile.objects.count() == 1
    assert User.objects.count() == 1
    assert client.session[GUEST_TOKEN_SESSION_KEY] == first_token
    profile = GuestProfile.objects.get()
    assert ShortURL.objects.filter(owner=profile.user).count() == 2
    assert profile.user.short_urls.count() == 2


def test_anonymous_creations_from_different_clients_get_distinct_guests():
    first_client = Client()
    second_client = Client()

    post_create(first_client, "https://example.com/client-one")
    post_create(second_client, "https://example.com/client-two")

    assert GuestProfile.objects.count() == 2
    assert User.objects.count() == 2
    assert (
        first_client.session[GUEST_TOKEN_SESSION_KEY]
        != second_client.session[GUEST_TOKEN_SESSION_KEY]
    )
    owners = set(ShortURL.objects.values_list("owner_id", flat=True))
    assert len(owners) == 2


def test_anonymous_creation_ignores_posted_owner_and_short_code(client):
    registered = create_user()
    post_create(
        client,
        "https://example.com/guest-owned",
        owner=registered.pk,
        short_code="HACKED1",
        click_count=500,
    )

    link = ShortURL.objects.get()
    guest_profile = GuestProfile.objects.get()
    assert link.owner == guest_profile.user
    assert link.owner != registered
    assert link.short_code != "HACKED1"
    assert link.click_count == 0
    assert registered.short_urls.count() == 0


def test_anonymous_creation_post_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)

    response = csrf_client.post(
        reverse("shortener:create"),
        {"destination_url": "https://example.com/no-csrf"},
    )

    assert response.status_code == 403
    assert ShortURL.objects.count() == 0
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0


def test_anonymous_creation_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("shortener:create"))
    token = page.cookies["csrftoken"].value

    with patch("apps.shortener.models.generate_short_code", return_value="GuestCS"):
        response = csrf_client.post(
            reverse("shortener:create"),
            {
                "destination_url": "https://example.com/with-csrf",
                "csrfmiddlewaretoken": token,
            },
        )

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert ShortURL.objects.filter(short_code="GuestCS").exists()
    assert GuestProfile.objects.count() == 1


def test_anonymous_creation_collision_failure_rolls_back_guest_identity(client, caplog):
    registered = create_user()
    ShortURL.objects.create(
        owner=registered,
        destination_url="https://example.com/existing",
        short_code="AAAAAAA",
    )
    before_users = User.objects.count()

    with patch("apps.shortener.models.generate_short_code", return_value="AAAAAAA"):
        response = post_create(client, "https://example.com/new")

    assert response.status_code == 200
    assert "generate a unique short link" in response.content.decode().lower()
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == before_users
    assert ShortURL.objects.count() == 1
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert "Short code generation failed for guest link creation" in caplog.text


def test_anonymous_expired_guest_token_creates_fresh_guest_identity(client):
    post_create(client, "https://example.com/first")
    old_profile = GuestProfile.objects.get()
    old_token = client.session[GUEST_TOKEN_SESSION_KEY]
    old_profile.expires_at = timezone.now() - timedelta(seconds=1)
    old_profile.save(update_fields=["expires_at"])

    response = post_create(client, "https://example.com/second")

    assert response.status_code == 302
    assert GuestProfile.objects.count() == 2
    new_profile = GuestProfile.objects.exclude(pk=old_profile.pk).get()
    new_token = client.session[GUEST_TOKEN_SESSION_KEY]
    assert new_token != old_token
    assert new_profile.token_hash == hash_guest_token(new_token)
    new_link = ShortURL.objects.get(destination_url="https://example.com/second")
    assert new_link.owner == new_profile.user
    assert old_profile.user.short_urls.count() == 1


def test_authenticated_user_creation_ignores_pending_guest_session(client):
    post_create(client, "https://example.com/guest-link")
    guest_profile = GuestProfile.objects.get()
    guest_link = ShortURL.objects.get()
    registered = create_user()
    client.force_login(registered)
    raw_guest_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = post_create(client, "http://127.0.0.1/registered-only")

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    registered_link = ShortURL.objects.exclude(pk=guest_link.pk).get()
    assert registered_link.owner == registered
    assert registered_link.destination_url == "http://127.0.0.1/registered-only"
    assert guest_profile.user.short_urls.count() == 1
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_guest_token


# Guest throttling and link limits


def test_guest_session_creation_limit_blocks_excess_creation(client, settings):
    settings.GUEST_CREATE_SESSION_LIMIT = 2
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 20
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 50

    assert post_create(client, "https://example.com/one").status_code == 302
    assert post_create(client, "https://example.com/two").status_code == 302
    response = post_create(client, "https://example.com/three")

    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0
    assert response["Retry-After"].isdigit()
    form = response.context["form"]
    assert "too quickly" in form.non_field_errors()[0].lower()
    assert "too quickly" in response.content.decode().lower()
    assert ShortURL.objects.count() == 2
    assert GuestProfile.objects.count() == 1


def test_guest_ip_hourly_limit_blocks_new_guest_identity_creation(client, settings):
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 2
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 50
    settings.GUEST_CREATE_SESSION_LIMIT = 5

    assert post_create(client, "https://example.com/one").status_code == 302
    assert post_create(client, "https://example.com/two").status_code == 302
    second_client = Client()
    response = post_create(second_client, "https://example.com/three")

    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0
    assert "too quickly" in response.content.decode().lower()
    assert ShortURL.objects.count() == 2
    assert GuestProfile.objects.count() == 1
    assert User.objects.count() == 1
    assert GUEST_TOKEN_SESSION_KEY not in second_client.session


def test_guest_ip_daily_limit_is_enforced(client, settings):
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 20
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 1
    settings.GUEST_CREATE_SESSION_LIMIT = 5

    assert post_create(client, "https://example.com/one").status_code == 302
    response = post_create(client, "https://example.com/two")

    assert response.status_code == 429
    assert ShortURL.objects.count() == 1
    assert GuestProfile.objects.count() == 1
    assert GuestProfile.objects.get().user.short_urls.count() == 1


def test_guest_active_link_cap_blocks_additional_links(client, settings):
    settings.GUEST_MAX_ACTIVE_LINKS = 2
    settings.GUEST_CREATE_SESSION_LIMIT = 5
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 20
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 50

    assert post_create(client, "https://example.com/one").status_code == 302
    assert post_create(client, "https://example.com/two").status_code == 302
    response = post_create(client, "https://example.com/three")

    assert response.status_code == 429
    assert "hold up to 2 links" in response.content.decode()
    assert ShortURL.objects.count() == 2
    assert GuestProfile.objects.count() == 1


def test_guest_rate_limit_message_has_no_token_and_carries_retry_after(client, settings):
    settings.GUEST_CREATE_SESSION_LIMIT = 1
    post_create(client, "https://example.com/one")
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = post_create(client, "https://example.com/two")

    assert response.status_code == 429
    assert raw_token not in response.content.decode()
    assert int(response["Retry-After"]) > 0


def test_registered_user_creation_is_not_throttled_or_restricted_to_public_urls(client, settings):
    settings.GUEST_CREATE_SESSION_LIMIT = 1
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 1
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 1
    settings.GUEST_MAX_ACTIVE_LINKS = 1
    user = create_user()
    client.force_login(user)

    first = post_create(client, "http://127.0.0.1/first")
    second = post_create(client, "https://example.com/second")

    assert first.status_code == 302
    assert first["Location"] == "/links/"
    assert second.status_code == 302
    assert second["Location"] == "/links/"
    assert ShortURL.objects.filter(owner=user).count() == 2
    assert GuestProfile.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0


def test_guest_limit_error_exposes_message_and_retry_after():
    error = GuestLimitError("Too many attempts.", retry_after=42)

    assert str(error) == "Too many attempts."
    assert error.message == "Too many attempts."
    assert error.retry_after == 42
