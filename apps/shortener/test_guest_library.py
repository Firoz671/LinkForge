"""Tests for guest link library, editing, deletion, and sliding TTL refresh."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.guest import GUEST_TOKEN_SESSION_KEY
from apps.accounts.models import GuestProfile, RateLimitBucket
from apps.accounts.throttling import GUEST_MUTATION_HOURLY_SCOPE, guest_session_key_hash
from apps.shortener.forms import GuestShortURLForm
from apps.shortener.models import Click, ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Quartz-Meadow-58-Lantern"


def create_user(username="alice", email="alice@example.com"):
    return User.objects.create_user(
        username=username,
        email=email,
        password=PASSWORD,
    )


def create_link(owner, *, code="Ab12Cd9", destination="https://example.com/destination"):
    return ShortURL.objects.create(
        owner=owner,
        destination_url=destination,
        short_code=code,
    )


def create_guest(client, *, destination="https://example.com/guest-link", code="Guest01"):
    with patch("apps.shortener.models.generate_short_code", return_value=code):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": destination},
        )
    assert response.status_code == 302
    assert response["Location"] == "/links/"
    link = ShortURL.objects.select_related("owner").get(short_code=code)
    profile = GuestProfile.objects.select_related("user").get(user=link.owner)
    return profile, link


def backdate_guest(profile, *, client=None):
    now = timezone.now()
    profile.last_seen_at = now - timedelta(days=10)
    profile.expires_at = now + timedelta(days=2)
    profile.save(update_fields=["last_seen_at", "expires_at"])
    if client is not None:
        session = client.session
        session.set_expiry(60)
        session.save()


def assert_guest_ttl_refreshed(profile, *, client):
    now = timezone.now()
    profile.refresh_from_db()
    assert profile.last_seen_at >= now - timedelta(seconds=5)
    assert now + timedelta(days=29) < profile.expires_at < now + timedelta(days=31)
    assert client.session.get_expiry_age() > 29 * 24 * 60 * 60


# Guest library listing


def test_guest_library_lists_only_own_links_with_guest_analytics_links(client):
    registered = create_user()
    registered_link = create_link(
        registered,
        code="REG1234",
        destination="https://example.com/registered",
    )
    other_guest_client = Client()
    _, other_guest_link = create_guest(
        other_guest_client,
        code="Other01",
        destination="https://example.com/other-guest",
    )
    profile, own_link = create_guest(
        client,
        code="Guest01",
        destination="https://example.com/own-guest",
    )
    second_link = create_link(
        profile.user, code="Guest02", destination="https://example.com/second"
    )
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "shortener/link_list.html" in [template.name for template in response.templates]
    listed = list(response.context["links"])
    assert {link.pk for link in listed} == {own_link.pk, second_link.pk}
    assert "https://example.com/own-guest" in content
    assert "https://example.com/second" in content
    assert "https://example.com/registered" not in content
    assert "https://example.com/other-guest" not in content
    assert "Create free account" in content
    assert "Sign in to claim" in content
    assert 'href="/accounts/login/?next=/links/"' in content
    assert 'href="/accounts/register/"' in content
    assert 'href="/dashboard/analytics/"' not in content
    assert f'href="/dashboard/links/{own_link.pk}/"' not in content
    assert f'href="/links/{own_link.pk}/analytics/"' in content
    assert f'href="/links/{second_link.pk}/analytics/"' in content
    assert f'href="/links/{other_guest_link.pk}/analytics/"' not in content
    assert f'href="/links/{registered_link.pk}/analytics/"' not in content
    assert f'aria-label="View analytics for /{own_link.short_code}"' in content
    assert f'href="{reverse("shortener:edit", args=[own_link.pk])}"' in content
    assert f'href="{reverse("shortener:delete", args=[own_link.pk])}"' in content
    assert raw_token not in content


def test_guest_library_shows_empty_state_after_creating_and_deleting_links(client):
    profile, link = create_guest(client)

    response = client.post(reverse("shortener:delete", args=[link.pk]), follow=True)

    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    content = response.content.decode()
    assert "No guest links yet." in content
    assert "Create a free account whenever you want to keep links permanently." in content
    assert "Short link /Guest01 deleted." in content
    assert 'href="/accounts/register/"' in content
    assert ShortURL.objects.filter(owner=profile.user).count() == 0


@pytest.mark.parametrize(
    "url_name",
    ["list", "edit", "delete"],
)
def test_anonymous_without_guest_is_redirected_to_login_from_library_routes(client, url_name):
    registered = create_user()
    link = create_link(registered)
    target = {
        "list": reverse("shortener:list"),
        "edit": reverse("shortener:edit", args=[link.pk]),
        "delete": reverse("shortener:delete", args=[link.pk]),
    }[url_name]

    response = client.get(target)

    assert response.status_code == 302
    assert response["Location"] == f"/accounts/login/?next={target}"


def test_expired_guest_cannot_access_library_and_token_is_cleared(client):
    profile, link = create_guest(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])
    list_url = reverse("shortener:list")

    response = client.get(list_url)

    assert response.status_code == 302
    assert response["Location"] == f"/accounts/login/?next={list_url}"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert client.get(reverse("shortener:edit", args=[link.pk])).status_code == 302
    assert client.get(reverse("shortener:delete", args=[link.pk])).status_code == 302
    assert raw_token


def test_invalid_guest_token_is_cleared_and_redirects_to_login(client):
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = "not-a-real-guest-token"
    session.save()
    list_url = reverse("shortener:list")

    response = client.get(list_url)

    assert response.status_code == 302
    assert response["Location"] == f"/accounts/login/?next={list_url}"
    assert GUEST_TOKEN_SESSION_KEY not in client.session


# Sliding TTL refresh


def test_guest_library_visit_refreshes_sliding_ttl_and_session_expiry(client):
    profile, _ = create_guest(client)
    backdate_guest(profile, client=client)

    response = client.get(reverse("shortener:list"))

    assert response.status_code == 200
    assert_guest_ttl_refreshed(profile, client=client)
    assert client.session[GUEST_TOKEN_SESSION_KEY]


@pytest.mark.parametrize(
    "action",
    ["edit_get", "edit_post", "delete_get", "delete_post"],
)
def test_guest_management_actions_refresh_sliding_ttl_and_session_expiry(client, action):
    profile, link = create_guest(client)
    backdate_guest(profile, client=client)
    edit_url = reverse("shortener:edit", args=[link.pk])
    delete_url = reverse("shortener:delete", args=[link.pk])

    if action == "edit_get":
        response = client.get(edit_url)
    elif action == "edit_post":
        response = client.post(
            edit_url,
            {"destination_url": "https://example.com/updated"},
        )
    elif action == "delete_get":
        response = client.get(delete_url)
    else:
        response = client.post(delete_url)

    assert response.status_code in {200, 302}
    assert_guest_ttl_refreshed(profile, client=client)


def test_existing_guest_second_creation_refreshes_sliding_ttl(client):
    profile, _ = create_guest(client, code="Guest01")
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    backdate_guest(profile, client=client)

    with patch("apps.shortener.models.generate_short_code", return_value="Guest02"):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": "https://example.com/second"},
        )

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert GuestProfile.objects.count() == 1
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert_guest_ttl_refreshed(profile, client=client)


def test_not_found_or_rate_limited_guest_requests_do_not_refresh_ttl(client, settings):
    profile, link = create_guest(client)
    registered = create_user()
    foreign = create_link(registered, code="Foreign", destination="https://example.com/f")
    now = timezone.now()
    short_expiry = now + timedelta(days=1)
    profile.last_seen_at = now - timedelta(days=10)
    profile.expires_at = short_expiry
    profile.save(update_fields=["last_seen_at", "expires_at"])

    not_found = client.get(reverse("shortener:edit", args=[foreign.pk]))

    profile.refresh_from_db()
    assert not_found.status_code == 404
    assert profile.expires_at == short_expiry

    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    first = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": "https://example.com/once"},
    )
    profile.expires_at = short_expiry
    profile.save(update_fields=["expires_at"])
    limited = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": "https://example.com/twice"},
    )

    profile.refresh_from_db()
    assert first.status_code == 302
    assert limited.status_code == 429
    assert profile.expires_at == short_expiry


# Guest editing


def test_guest_edit_page_uses_public_guest_form(client):
    profile, link = create_guest(client, destination="https://example.com/original")

    response = client.get(reverse("shortener:edit", args=[link.pk]))
    content = response.content.decode()

    assert response.status_code == 200
    assert isinstance(response.context["form"], GuestShortURLForm)
    assert response.context["form"]["destination_url"].value() == "https://example.com/original"
    assert f'action="/links/{link.pk}/edit/"' in content
    assert "public address" in content
    assert "Edit destination." in content
    assert "Save destination" in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert client.session[GUEST_TOKEN_SESSION_KEY] not in content


def test_guest_can_update_own_destination_and_preserve_metadata(client):
    profile, link = create_guest(client, destination="https://example.com/old")
    link.record_click()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": "  https://example.com/new  "},
        follow=True,
    )

    link.refresh_from_db()
    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert "Destination updated for /Guest01." in content
    assert "https://example.com/new" in content
    assert raw_token not in content
    assert link.destination_url == "https://example.com/new"
    assert link.owner == profile.user
    assert link.short_code == "Guest01"
    assert link.click_count == 1
    assert Click.objects.filter(short_url=link).count() == 1


@pytest.mark.parametrize(
    "destination",
    [
        "http://127.0.0.1/",
        "http://localhost/",
        "http://10.0.0.5/",
        "http://printer.local/",
        "https://[::ffff:192.168.1.5]/",
    ],
)
def test_guest_edit_rejects_non_public_destination_without_changing_link(client, destination):
    _, link = create_guest(client, destination="https://example.com/original")

    response = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": destination},
    )

    link.refresh_from_db()
    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert "public hostname or IP address" in response.content.decode()
    assert link.destination_url == "https://example.com/original"


def test_registered_user_can_still_edit_to_private_destination_without_guest_throttling(
    client, settings
):
    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    user = create_user()
    link = create_link(user, destination="https://example.com/original")
    client.force_login(user)
    edit_url = reverse("shortener:edit", args=[link.pk])

    first = client.post(edit_url, {"destination_url": "http://127.0.0.1/internal"})
    second = client.post(edit_url, {"destination_url": "https://example.com/twice"})

    link.refresh_from_db()
    assert first.status_code == 302
    assert second.status_code == 302
    assert link.destination_url == "https://example.com/twice"
    assert RateLimitBucket.objects.count() == 0


def test_guest_cannot_edit_foreign_guest_or_registered_links(client):
    registered = create_user()
    registered_link = create_link(
        registered,
        code="Reg1234",
        destination="https://example.com/registered",
    )
    other_client = Client()
    _, other_guest_link = create_guest(
        other_client,
        code="Other01",
        destination="https://example.com/other-guest",
    )
    create_guest(client, code="Guest01")

    for link in (registered_link, other_guest_link):
        edit_url = reverse("shortener:edit", args=[link.pk])
        get_response = client.get(edit_url)
        post_response = client.post(
            edit_url,
            {"destination_url": "https://example.com/hijacked"},
        )
        link.refresh_from_db()
        assert get_response.status_code == 404
        assert post_response.status_code == 404
        assert link.destination_url != "https://example.com/hijacked"


def test_registered_user_cannot_edit_guest_link(client):
    guest_client = Client()
    _, guest_link = create_guest(guest_client)
    user = create_user()
    client.force_login(user)
    edit_url = reverse("shortener:edit", args=[guest_link.pk])

    assert client.get(edit_url).status_code == 404
    assert (
        client.post(
            edit_url,
            {"destination_url": "https://example.com/hijacked"},
        ).status_code
        == 404
    )


def test_guest_edit_is_throttled_per_guest_session_without_leaking_token(client, settings):
    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    _, first_link = create_guest(client, code="Guest01")
    _, second_link = create_guest(client, code="Guest02")
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    first = client.post(
        reverse("shortener:edit", args=[first_link.pk]),
        {"destination_url": "https://example.com/first-updated"},
    )
    second = client.post(
        reverse("shortener:edit", args=[second_link.pk]),
        {"destination_url": "https://example.com/second-updated"},
    )

    second_link.refresh_from_db()
    assert first.status_code == 302
    assert second.status_code == 429
    assert int(second["Retry-After"]) > 0
    assert "too quickly" in second.content.decode().lower()
    assert "too quickly" in second.context["form"].non_field_errors()[0].lower()
    assert raw_token not in second.content.decode()
    assert second_link.destination_url == "https://example.com/guest-link"
    bucket = RateLimitBucket.objects.get(scope=GUEST_MUTATION_HOURLY_SCOPE)
    assert bucket.key_hash == guest_session_key_hash(raw_token)
    assert raw_token not in bucket.key_hash


def test_guest_edit_get_does_not_consume_mutation_limit(client, settings):
    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    _, link = create_guest(client)
    edit_url = reverse("shortener:edit", args=[link.pk])

    assert client.get(edit_url).status_code == 200
    response = client.post(edit_url, {"destination_url": "https://example.com/updated"})

    assert response.status_code == 302
    assert RateLimitBucket.objects.filter(scope=GUEST_MUTATION_HOURLY_SCOPE).count() == 1


def test_guest_edit_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("shortener:create"))
    csrf_token = page.cookies["csrftoken"].value
    with patch("apps.shortener.models.generate_short_code", return_value="GuestCS"):
        create_response = csrf_client.post(
            reverse("shortener:create"),
            {
                "destination_url": "https://example.com/guest",
                "csrfmiddlewaretoken": csrf_token,
            },
        )
    assert create_response.status_code == 302
    link = ShortURL.objects.get(short_code="GuestCS")
    edit_url = reverse("shortener:edit", args=[link.pk])

    response = csrf_client.post(
        edit_url,
        {"destination_url": "https://example.com/no-csrf"},
    )

    link.refresh_from_db()
    assert response.status_code == 403
    assert link.destination_url == "https://example.com/guest"


# Guest deletion


def test_guest_delete_confirmation_page_does_not_delete_or_consume_mutation_limit(client, settings):
    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    _, link = create_guest(client)
    link.record_click()

    response = client.get(reverse("shortener:delete", args=[link.pk]))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["link"] == link
    assert "Delete this link?" in content
    assert "1 recorded click" in content
    assert f'action="/links/{link.pk}/delete/"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert Click.objects.filter(short_url=link).count() == 1
    assert RateLimitBucket.objects.filter(scope=GUEST_MUTATION_HOURLY_SCOPE).count() == 0


def test_guest_can_delete_own_link_and_clicks_cascade(client):
    profile, doomed = create_guest(client, code="Guest01")
    kept = create_link(profile.user, code="Guest02", destination="https://example.com/keep")
    doomed.record_click()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.post(reverse("shortener:delete", args=[doomed.pk]), follow=True)

    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert "Short link /Guest01 deleted." in content
    assert "https://example.com/keep" in content
    assert raw_token not in content
    assert not ShortURL.objects.filter(pk=doomed.pk).exists()
    assert ShortURL.objects.filter(pk=kept.pk).exists()
    assert Click.objects.count() == 0


def test_guest_cannot_delete_foreign_guest_or_registered_links(client):
    registered = create_user()
    registered_link = create_link(registered, code="Reg1234")
    registered_link.record_click()
    other_client = Client()
    _, other_guest_link = create_guest(other_client, code="Other01")
    other_guest_link.record_click()
    create_guest(client, code="Guest01")

    for link in (registered_link, other_guest_link):
        delete_url = reverse("shortener:delete", args=[link.pk])
        assert client.get(delete_url).status_code == 404
        assert client.post(delete_url).status_code == 404
        assert ShortURL.objects.filter(pk=link.pk).exists()
        assert Click.objects.filter(short_url=link).count() == 1


def test_registered_user_cannot_delete_guest_link(client):
    guest_client = Client()
    _, guest_link = create_guest(guest_client)
    guest_link.record_click()
    user = create_user()
    client.force_login(user)
    delete_url = reverse("shortener:delete", args=[guest_link.pk])

    assert client.get(delete_url).status_code == 404
    assert client.post(delete_url).status_code == 404
    assert ShortURL.objects.filter(pk=guest_link.pk).exists()
    assert Click.objects.filter(short_url=guest_link).count() == 1


def test_guest_delete_is_throttled_per_guest_session_without_leaking_token(client, settings):
    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    profile, first_link = create_guest(client, code="Guest01")
    _, second_link = create_guest(client, code="Guest02")
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    first = client.post(reverse("shortener:delete", args=[first_link.pk]))
    second = client.post(reverse("shortener:delete", args=[second_link.pk]))

    assert first.status_code == 302
    assert not ShortURL.objects.filter(pk=first_link.pk).exists()
    assert second.status_code == 429
    assert int(second["Retry-After"]) > 0
    assert "too quickly" in second.content.decode().lower()
    assert "too quickly" in second.context["mutation_error"].lower()
    assert raw_token not in second.content.decode()
    assert ShortURL.objects.filter(pk=second_link.pk).exists()
    assert ShortURL.objects.filter(owner=profile.user).count() == 1
    bucket = RateLimitBucket.objects.get(scope=GUEST_MUTATION_HOURLY_SCOPE)
    assert bucket.key_hash == guest_session_key_hash(raw_token)


def test_guest_delete_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("shortener:create"))
    csrf_token = page.cookies["csrftoken"].value
    with patch("apps.shortener.models.generate_short_code", return_value="GuestCS"):
        csrf_client.post(
            reverse("shortener:create"),
            {
                "destination_url": "https://example.com/guest",
                "csrfmiddlewaretoken": csrf_token,
            },
        )
    link = ShortURL.objects.get(short_code="GuestCS")

    response = csrf_client.post(reverse("shortener:delete", args=[link.pk]))

    assert response.status_code == 403
    assert ShortURL.objects.filter(pk=link.pk).exists()


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_guest_delete_rejects_methods_other_than_get_and_post(client, method):
    _, link = create_guest(client)

    response = getattr(client, method)(reverse("shortener:delete", args=[link.pk]))

    assert response.status_code == 405
    assert ShortURL.objects.filter(pk=link.pk).exists()


def test_registered_user_delete_is_not_throttled(client, settings):
    settings.GUEST_MUTATION_HOURLY_LIMIT = 1
    user = create_user()
    first = create_link(user, code="First01")
    second = create_link(user, code="Second1")
    client.force_login(user)

    first_response = client.post(reverse("shortener:delete", args=[first.pk]))
    second_response = client.post(reverse("shortener:delete", args=[second.pk]))

    assert first_response.status_code == 302
    assert second_response.status_code == 302
    assert ShortURL.objects.filter(owner=user).count() == 0
    assert RateLimitBucket.objects.count() == 0
