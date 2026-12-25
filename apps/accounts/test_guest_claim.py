"""Tests for the verified guest-link claim flow."""

import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.claims import (
    ClaimExpiredError,
    ClaimUnavailableError,
    claim_guest_links,
    get_pending_guest_claim,
)
from apps.accounts.guest import (
    GUEST_TOKEN_SESSION_KEY,
    bind_guest_session,
    create_guest_identity,
    hash_guest_token,
)
from apps.accounts.models import GuestProfile, RateLimitBucket
from apps.accounts.throttling import (
    GUEST_CLAIM_HOURLY_SCOPE,
    account_key_hash,
)
from apps.shortener.models import Click, ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Quartz-Meadow-58-Lantern"
OTHER_PASSWORD = "Violet-Harbor-42-Tide"
CLAIM_URL_NAME = "accounts:claim"


def create_user(username="alice", email="alice@example.com", password=PASSWORD):
    return User.objects.create_user(username=username, email=email, password=password)


def register_data(username="newuser", email="newuser@example.com", **overrides):
    data = {
        "username": username,
        "email": email,
        "password1": PASSWORD,
        "password2": PASSWORD,
    }
    data.update(overrides)
    return data


def create_guest_link(
    client,
    *,
    code="Guest01",
    destination="https://example.com/guest-link",
    clicks=0,
):
    with patch("apps.shortener.models.generate_short_code", return_value=code):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": destination},
        )
    assert response.status_code == 302
    assert response["Location"] == "/links/"
    link = ShortURL.objects.select_related("owner").get(short_code=code)
    profile = GuestProfile.objects.select_related("user").get(user=link.owner)
    for _ in range(clicks):
        link.record_click()
    link.refresh_from_db()
    return profile, link


def attach_pending_guest(
    client, user, *, code="Attach1", destination="https://example.com/attached"
):
    profile, raw_token = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code=code,
        destination_url=destination,
    )
    client.force_login(user)
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = raw_token
    session.save()
    return profile, raw_token, link


def get_claim_page(client, **params):
    return client.get(reverse(CLAIM_URL_NAME), params)


def post_claim(client, *, follow=False, **data):
    return client.post(reverse(CLAIM_URL_NAME), data, follow=follow)


def squash(content):
    return " ".join(content.split())


def extract_claim_form(content):
    match = re.search(
        rf'<form\b[^>]*action="{re.escape(reverse(CLAIM_URL_NAME))}"[^>]*>.*?</form>',
        content,
        re.DOTALL,
    )
    assert match is not None
    return match.group(0)


def extract_anchor(content, href):
    match = re.search(rf'<a\b[^>]*\bhref="{re.escape(href)}"[^>]*>.*?</a>', content, re.DOTALL)
    assert match is not None
    return match.group(0)


# Routing, authentication, and pending-claim entry points


def test_claim_url_resolves():
    assert reverse(CLAIM_URL_NAME) == "/accounts/claim/"


def test_anonymous_claim_access_redirects_to_login_without_clearing_guest(client):
    create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    target = reverse(CLAIM_URL_NAME)

    get_response = client.get(target)
    post_response = client.post(target)

    for response in (get_response, post_response):
        assert response.status_code == 302
        assert response["Location"] == f"/accounts/login/?next={target}"
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert GuestProfile.objects.count() == 1
    assert ShortURL.objects.count() == 1
    assert ShortURL.objects.get().owner.guest_profile.pk is not None


def test_authenticated_user_without_pending_guest_redirects_to_dashboard(client):
    client.force_login(create_user())

    response = get_claim_page(client)

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_authenticated_user_without_pending_guest_honors_safe_next(client):
    client.force_login(create_user())

    response = get_claim_page(client, next="/links/")

    assert response.status_code == 302
    assert response["Location"] == "/links/"


def test_authenticated_user_without_pending_guest_ignores_unsafe_next(client):
    client.force_login(create_user())

    response = get_claim_page(client, next="https://evil.example/phish")

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_login_with_pending_guest_links_redirects_to_claim_page(client):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()

    response = client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/accounts/claim/"
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert client.session["_auth_user_id"] == str(user.pk)
    assert link.owner == profile.user
    assert link.owner != user
    assert get_pending_guest_claim(response.wsgi_request).link_count == 1


def test_registration_with_pending_guest_links_redirects_to_claim_page(client):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.post(
        reverse("accounts:register"),
        register_data(),
    )

    user = User.objects.get(username="newuser")
    assert response.status_code == 302
    assert response["Location"] == "/accounts/claim/"
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert client.session["_auth_user_id"] == str(user.pk)
    assert link.owner == profile.user
    assert link.owner != user


def test_login_with_pending_guest_links_preserves_safe_next_on_claim_url(client):
    create_guest_link(client)
    user = create_user()

    response = client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD, "next": "/links/"},
    )

    assert response.status_code == 302
    parsed = urlsplit(response["Location"])
    assert parsed.path == "/accounts/claim/"
    assert parse_qs(parsed.query) == {"next": ["/links/"]}


def test_login_with_pending_guest_links_drops_unsafe_next(client):
    create_guest_link(client)
    user = create_user()

    response = client.post(
        reverse("accounts:login"),
        {
            "username": user.username,
            "password": PASSWORD,
            "next": "https://evil.example/phish",
        },
    )

    assert response.status_code == 302
    assert response["Location"] == "/accounts/claim/"


def test_login_without_guest_links_clears_empty_guest_token_and_uses_dashboard(client):
    profile, raw_token = create_guest_identity()
    user = create_user()
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = raw_token
    session.save()

    response = client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert GuestProfile.objects.filter(pk=profile.pk).exists()


def test_login_with_expired_guest_links_clears_token_and_uses_dashboard(client):
    profile, link = create_guest_link(client)
    user = create_user()
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])

    response = client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    link.refresh_from_db()
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()


def test_register_with_pending_guest_links_preserves_safe_next_on_claim_url(client):
    create_guest_link(client)

    response = client.post(
        reverse("accounts:register"),
        register_data(next="/links/"),
    )

    assert response.status_code == 302
    parsed = urlsplit(response["Location"])
    assert parsed.path == "/accounts/claim/"
    assert parse_qs(parsed.query) == {"next": ["/links/"]}


# Claim page rendering and "Not now"


def test_claim_page_lists_pending_links_without_leaking_tokens(client):
    profile, first = create_guest_link(
        client,
        code="Guest01",
        destination="https://example.com/first",
        clicks=2,
    )
    _, second = create_guest_link(
        client,
        code="Guest02",
        destination="https://example.com/second",
        clicks=1,
    )
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)

    response = get_claim_page(client)
    content = response.content.decode()
    template_names = [template.name for template in response.templates]

    assert response.status_code == 200
    assert "accounts/claim.html" in template_names
    assert "base.html" in template_names
    assert response.context["pending_link_count"] == 2
    assert {link.pk for link in response.context["pending_links"]} == {first.pk, second.pk}
    assert response.context["total_pending_clicks"] == 3
    assert response.context["skip_url"] == "/dashboard/"
    assert "Claim your guest links." in content
    assert "2 guest links" in squash(content)
    assert "ready to move into" in squash(content)
    assert "<strong>alice</strong>" in content
    assert "/Guest01" in content
    assert "/Guest02" in content
    assert "https://example.com/first" in content
    assert "https://example.com/second" in content
    assert "3 clicks" in content
    claim_form = extract_claim_form(content)
    assert 'method="post"' in claim_form
    assert 'name="csrfmiddlewaretoken"' in claim_form
    assert "Claim 2 links" in claim_form
    assert 'data-pending-label="Claiming links..."' in claim_form
    assert "Not now" in content
    skip_anchors = re.findall(r'<a\b[^>]*href="/dashboard/"[^>]*>.*?</a>', content, re.DOTALL)
    assert any("Not now" in anchor for anchor in skip_anchors)
    assert raw_token not in content
    assert profile.token_hash not in content
    assert profile.user.username not in content
    assert PASSWORD not in content
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 0

    for template_response in response.templates:
        assert raw_token not in str(template_response)


def test_claim_page_singular_copy_for_one_link(client):
    create_guest_link(client)
    client.force_login(create_user())

    response = get_claim_page(client)
    content = response.content.decode()

    assert response.status_code == 200
    assert "1 guest\n              link" in content
    assert "Claim 1 link" in content


def test_not_now_preserves_pending_claim_and_shows_return_entry_point(client):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)

    claim_page = get_claim_page(client)
    assert claim_page.status_code == 200
    assert extract_anchor(claim_page.content.decode(), "/dashboard/") is not None

    dashboard = client.get(reverse("dashboard:overview"))
    content = dashboard.content.decode()
    assert dashboard.status_code == 200
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert "guest link ready to claim" in squash(content)
    assert 'href="/accounts/claim/"' in content
    assert "Claim guest links" in content
    assert link.destination_url not in content

    claim_again = get_claim_page(client)
    assert claim_again.status_code == 200
    assert claim_again.context["pending_link_count"] == 1
    assert GuestProfile.objects.filter(pk=profile.pk).exists()


def test_claim_banner_is_suppressed_on_claim_page(client):
    attach_pending_guest(client, create_user())

    response = get_claim_page(client)
    content = response.content.decode()

    assert response.status_code == 200
    assert "ready to claim from this browser session" not in content
    assert content.count("Claim guest links") == 0


def test_skip_post_preserves_pending_claim_without_consuming_limit(client, settings):
    settings.GUEST_CLAIM_HOURLY_LIMIT = 1
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)

    skipped = post_claim(client, action="skip")

    assert skipped.status_code == 302
    assert skipped["Location"] == "/dashboard/"
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    link.refresh_from_db()
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 0

    claimed = post_claim(client)
    assert claimed.status_code == 302
    link.refresh_from_db()
    assert link.owner == user


def test_claim_page_honors_safe_next_for_skip_and_hidden_input(client):
    create_guest_link(client)
    client.force_login(create_user())

    response = get_claim_page(client, next="/links/")
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["next"] == "/links/"
    assert response.context["skip_url"] == "/links/"
    assert 'name="next" value="/links/"' in content
    assert extract_anchor(content, "/links/") is not None


def test_claim_page_omits_unsafe_next_from_hidden_input_and_skip_link(client):
    create_guest_link(client)
    client.force_login(create_user())

    response = get_claim_page(client, next="https://evil.example/phish")
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["next"] == ""
    assert response.context["skip_url"] == "/dashboard/"
    assert 'value="https://evil.example/phish"' not in content
    assert 'href="https://evil.example/phish"' not in content
    assert 'name="next"' not in content


# Successful transfer and preserved data


def test_claiming_transfers_all_guest_links_and_preserves_history(client, caplog):
    profile, first = create_guest_link(
        client,
        code="Guest01",
        destination="https://example.com/first",
        clicks=2,
    )
    _, second = create_guest_link(
        client,
        code="Guest02",
        destination="https://example.com/second",
        clicks=1,
    )
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    original_first = {
        "destination_url": first.destination_url,
        "short_code": first.short_code,
        "created_at": first.created_at,
        "updated_at": first.updated_at,
        "click_count": first.click_count,
    }
    original_second = {
        "destination_url": second.destination_url,
        "short_code": second.short_code,
        "created_at": second.created_at,
        "updated_at": second.updated_at,
        "click_count": second.click_count,
    }
    first_clicks = sorted(first.clicks.values_list("pk", "clicked_at"))
    second_clicks = sorted(second.clicks.values_list("pk", "clicked_at"))
    user = create_user()
    client.force_login(user)

    response = post_claim(client, follow=True)

    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain == [("/dashboard/", 302)]
    assert "Claimed 2 guest links to your account." in content
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert GuestProfile.objects.count() == 0
    assert User.objects.filter(pk=user.pk).exists()
    assert User.objects.count() == 1
    assert ShortURL.objects.count() == 2
    assert set(ShortURL.objects.values_list("owner_id", flat=True)) == {user.pk}

    for link, original, clicks in (
        (first, original_first, first_clicks),
        (second, original_second, second_clicks),
    ):
        link.refresh_from_db()
        assert link.owner == user
        assert link.destination_url == original["destination_url"]
        assert link.short_code == original["short_code"]
        assert link.created_at == original["created_at"]
        assert link.updated_at == original["updated_at"]
        assert link.click_count == original["click_count"]
        assert sorted(link.clicks.values_list("pk", "clicked_at")) == clicks

    assert Click.objects.count() == 3
    callbacks = get_messages(response.wsgi_request)
    assert [message.message for message in callbacks][-1] == (
        "Claimed 2 guest links to your account."
    )
    assert raw_token not in content
    assert raw_token not in caplog.text
    assert raw_token not in response["Location"] if "Location" in response else True
    for bucket in RateLimitBucket.objects.all():
        assert raw_token not in bucket.key_hash
        assert profile.token_hash not in bucket.key_hash
    assert PASSWORD not in content


def test_claim_with_single_link_uses_singular_message(client):
    create_guest_link(client)
    client.force_login(create_user())

    response = post_claim(client, follow=True)

    assert response.status_code == 200
    assert "Claimed 1 guest link to your account." in response.content.decode()


def test_claim_links_are_visible_in_account_library_and_dashboard_analytics(client):
    _, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)

    response = post_claim(client)
    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert client.session.get(GUEST_TOKEN_SESSION_KEY) is None
    assert raw_token

    library = client.get(reverse("shortener:list"))
    library_content = library.content.decode()
    analytics = client.get(reverse("shortener:analytics", args=[link.pk]))
    dashboard_analytics = client.get(reverse("dashboard:link-detail", args=[link.pk]))

    assert library.status_code == 200
    assert link.destination_url in library_content
    assert f"/{link.short_code}" in library_content
    assert "Claim guest links" not in library_content
    assert analytics.status_code == 200
    assert analytics.context["guest_analytics"] is False
    assert dashboard_analytics.status_code == 200
    assert dashboard_analytics.context["link"].owner == user


def test_claim_honors_safe_next_after_transfer(client):
    create_guest_link(client)
    user = create_user()
    client.force_login(user)

    response = post_claim(client, next="/links/", follow=True)

    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert ShortURL.objects.get().owner == user


def test_claim_ignores_unsafe_next_after_transfer(client):
    create_guest_link(client)
    user = create_user()
    client.force_login(user)

    response = post_claim(client, next="https://evil.example/phish")

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert ShortURL.objects.get().owner == user


def test_claim_consumes_hashed_account_claim_bucket(client):
    create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)

    assert post_claim(client).status_code == 302

    bucket = RateLimitBucket.objects.get(scope=GUEST_CLAIM_HOURLY_SCOPE)
    assert bucket.count == 1
    assert bucket.key_hash == account_key_hash(user)
    assert raw_token not in bucket.key_hash
    assert str(user.pk) != bucket.key_hash
    assert bucket.key_hash != hash_guest_token(raw_token)


# Explicit POST, CSRF, and method restrictions


def test_claim_requires_csrf_token_and_keeps_ownership_without_it():
    csrf_client = Client(enforce_csrf_checks=True)
    user = create_user()
    profile, raw_token = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code="Csrf001",
        destination_url="https://example.com/csrf",
    )
    csrf_client.force_login(user)
    session = csrf_client.session
    session[GUEST_TOKEN_SESSION_KEY] = raw_token
    session.save()

    response = csrf_client.post(reverse(CLAIM_URL_NAME))

    link.refresh_from_db()
    assert response.status_code == 403
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert csrf_client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert RateLimitBucket.objects.count() == 0


def test_skip_post_without_csrf_token_is_rejected_without_changes():
    csrf_client = Client(enforce_csrf_checks=True)
    user = create_user()
    profile, raw_token = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code="Skip001",
        destination_url="https://example.com/skip",
    )
    csrf_client.force_login(user)
    session = csrf_client.session
    session[GUEST_TOKEN_SESSION_KEY] = raw_token
    session.save()

    response = csrf_client.post(reverse(CLAIM_URL_NAME), {"action": "skip"})

    assert response.status_code == 403
    assert csrf_client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    link.refresh_from_db()
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()


def test_claim_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    user = create_user()
    profile, raw_token = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code="Csrf002",
        destination_url="https://example.com/csrf",
    )
    csrf_client.force_login(user)
    session = csrf_client.session
    session[GUEST_TOKEN_SESSION_KEY] = raw_token
    session.save()

    page = csrf_client.get(reverse(CLAIM_URL_NAME))
    token_match = re.search(
        r'name="csrfmiddlewaretoken" value="([^"]+)"',
        page.content.decode(),
    )
    assert token_match is not None

    response = csrf_client.post(
        reverse(CLAIM_URL_NAME),
        {"csrfmiddlewaretoken": token_match.group(1)},
    )

    link.refresh_from_db()
    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert link.owner == user
    assert GUEST_TOKEN_SESSION_KEY not in csrf_client.session


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_claim_rejects_unsupported_methods_without_side_effects(client, method):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)

    response = getattr(client, method)(reverse(CLAIM_URL_NAME))

    link.refresh_from_db()
    assert response.status_code == 405
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 0


# Expiry, invalid tokens, replay, and cross-account isolation


def test_claim_page_clears_invalid_guest_token_and_redirects(client):
    client.force_login(create_user())
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = "not-a-real-token"
    session.save()

    response = get_claim_page(client)

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert ShortURL.objects.count() == 0


def test_claim_page_clears_empty_guest_token_and_redirects(client):
    profile, _ = create_guest_identity()
    raw_token = "raw-token-for-empty-guest"
    profile.token_hash = hash_guest_token(raw_token)
    profile.save(update_fields=["token_hash"])
    user = create_user()
    client.force_login(user)
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = raw_token
    session.save()

    response = get_claim_page(client)

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert GuestProfile.objects.filter(pk=profile.pk).exists()


def test_expired_guest_token_cannot_be_claimed_after_page_load(client):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)
    assert get_claim_page(client).status_code == 200

    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])
    response = post_claim(client)

    link.refresh_from_db()
    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert raw_token
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 0


def test_expired_token_is_cleared_on_authenticated_page_before_claim(client):
    profile, link = create_guest_link(client)
    user = create_user()
    client.force_login(user)
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])

    dashboard = client.get(reverse("dashboard:overview"))

    assert dashboard.status_code == 200
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert "Claim guest links" not in dashboard.content.decode()
    link.refresh_from_db()
    assert link.owner == profile.user


def test_claim_replay_with_old_token_does_not_transfer_again(client):
    profile, link = create_guest_link(client)
    old_token = client.session[GUEST_TOKEN_SESSION_KEY]
    alice = create_user(username="alice", email="alice@example.com")
    client.force_login(alice)
    assert post_claim(client).status_code == 302
    assert ShortURL.objects.get(pk=link.pk).owner == alice

    bob = create_user(
        username="bob",
        email="bob@example.com",
        password=OTHER_PASSWORD,
    )
    replay_client = Client()
    replay_client.force_login(bob)
    session = replay_client.session
    session[GUEST_TOKEN_SESSION_KEY] = old_token
    session.save()

    page = replay_client.get(reverse(CLAIM_URL_NAME))
    replay = replay_client.post(reverse(CLAIM_URL_NAME))

    assert page.status_code == 302
    assert page["Location"] == "/dashboard/"
    assert replay.status_code == 302
    assert replay["Location"] == "/dashboard/"
    assert GUEST_TOKEN_SESSION_KEY not in replay_client.session
    link.refresh_from_db()
    assert link.owner == alice
    assert bob.short_urls.count() == 0
    assert GuestProfile.objects.filter(pk=profile.pk).exists() is False


def test_repeated_claim_post_after_success_is_a_no_op(client):
    _, link = create_guest_link(client)
    user = create_user()
    client.force_login(user)
    first = post_claim(client)
    assert first.status_code == 302
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 1

    second = post_claim(client)

    assert second.status_code == 302
    assert second["Location"] == "/dashboard/"
    link.refresh_from_db()
    assert link.owner == user
    assert ShortURL.objects.count() == 1
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 1


def test_claim_ignores_untrusted_profile_and_owner_fields(client):
    alice_guest_client = Client()
    alice_profile, alice_link = create_guest_link(
        alice_guest_client,
        code="AliceG1",
        destination="https://example.com/alice-guest",
    )
    bob_guest_profile, bob_link = create_guest_link(
        client,
        code="BobG001",
        destination="https://example.com/bob-guest",
    )
    bob = create_user(username="bob", email="bob@example.com")
    client.force_login(bob)

    response = post_claim(
        client,
        profile_id=alice_profile.pk,
        owner=bob.pk,
        owner_id=bob.pk,
    )

    alice_link.refresh_from_db()
    bob_link.refresh_from_db()
    assert response.status_code == 302
    assert bob_link.owner == bob
    assert alice_link.owner == alice_profile.user
    assert GuestProfile.objects.filter(pk=alice_profile.pk).exists()
    assert GuestProfile.objects.filter(pk=bob_guest_profile.pk).exists() is False


def test_bob_without_alice_token_cannot_claim_alice_guest_links(client):
    alice_client = Client()
    alice_profile, alice_link = create_guest_link(alice_client)
    bob = create_user(username="bob", email="bob@example.com")
    client.force_login(bob)

    page = get_claim_page(client)
    post_claim(client)

    alice_link.refresh_from_db()
    assert page.status_code == 302
    assert page["Location"] == "/dashboard/"
    assert alice_link.owner == alice_profile.user
    assert bob.short_urls.count() == 0
    assert GuestProfile.objects.filter(pk=alice_profile.pk).exists()


def test_claimed_links_keep_redirecting_and_recording_clicks(client):
    _, link = create_guest_link(client, clicks=1)
    user = create_user()
    client.force_login(user)
    assert post_claim(client).status_code == 302

    response = client.get(reverse("shortener:redirect", args=[link.short_code]))

    link.refresh_from_db()
    assert response.status_code == 302
    assert response["Location"] == "https://example.com/guest-link"
    assert link.owner == user
    assert link.click_count == 2
    assert link.clicks.count() == 2


def test_logout_flushes_session_and_removes_guest_token(client):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    user = create_user()
    client.force_login(user)
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token

    response = client.post(reverse("accounts:logout"))

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in client.session
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    link.refresh_from_db()
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()

    login = client.post(
        reverse("accounts:login"),
        {"username": user.username, "password": PASSWORD},
    )
    assert login.status_code == 302
    assert login["Location"] == "/dashboard/"


def test_anonymous_logout_post_also_removes_guest_token(client):
    profile, link = create_guest_link(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.post(reverse("accounts:logout"))

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert raw_token
    link.refresh_from_db()
    assert link.owner == profile.user


# Claim throttling


def test_claim_is_throttled_per_account_without_leaking_tokens_or_links(client, settings):
    settings.GUEST_CLAIM_HOURLY_LIMIT = 1
    first_profile, first_link = create_guest_link(client, code="FirstG1")
    first_user = create_user()
    client.force_login(first_user)
    first = post_claim(client)
    assert first.status_code == 302
    assert ShortURL.objects.get(pk=first_link.pk).owner == first_user

    second_client = Client()
    second_profile, second_link = create_guest_link(second_client, code="SecondG")
    second_token = second_client.session[GUEST_TOKEN_SESSION_KEY]
    second_client.force_login(first_user)
    second = post_claim(second_client)

    second_link.refresh_from_db()
    assert second.status_code == 429
    assert int(second["Retry-After"]) > 0
    assert "claiming links too quickly" in second.content.decode().lower()
    assert "Please try again in about" in second.content.decode()
    assert second.context["claim_error"]
    assert "Claim 1 link" in second.content.decode()
    assert second_link.owner == second_profile.user
    assert GuestProfile.objects.filter(pk=second_profile.pk).exists()
    assert GuestProfile.objects.filter(pk=first_profile.pk).exists() is False
    assert second_client.session[GUEST_TOKEN_SESSION_KEY] == second_token
    buckets = list(RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).order_by("pk"))
    assert len(buckets) == 1
    assert buckets[0].key_hash == account_key_hash(first_user)
    assert buckets[0].count == 2
    for bucket in buckets:
        assert second_token not in bucket.key_hash
        assert first_profile.token_hash not in bucket.key_hash
    assert second_token not in second.content.decode()


def test_claim_get_does_not_consume_claim_limit(client, settings):
    settings.GUEST_CLAIM_HOURLY_LIMIT = 1
    create_guest_link(client)
    client.force_login(create_user())

    assert get_claim_page(client).status_code == 200
    assert get_claim_page(client).status_code == 200
    assert RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE).count() == 0
    assert post_claim(client).status_code == 302


def test_claim_rate_limit_is_scoped_per_account(client, settings):
    settings.GUEST_CLAIM_HOURLY_LIMIT = 1
    first_profile, _ = create_guest_link(client, code="FirstG1")
    first_user = create_user(username="alice", email="alice@example.com")
    client.force_login(first_user)
    assert post_claim(client).status_code == 302

    second_client = Client()
    second_profile, second_link = create_guest_link(second_client, code="SecondG")
    second_user = create_user(username="bob", email="bob@example.com")
    second_client.force_login(second_user)

    response = post_claim(second_client)

    second_link.refresh_from_db()
    assert response.status_code == 302
    assert second_link.owner == second_user
    assert not GuestProfile.objects.filter(pk=second_profile.pk).exists()
    buckets = list(RateLimitBucket.objects.filter(scope=GUEST_CLAIM_HOURLY_SCOPE))
    assert {bucket.key_hash for bucket in buckets} == {
        account_key_hash(first_user),
        account_key_hash(second_user),
    }
    assert first_profile.pk


# Direct service behavior and transactional safety


def test_get_pending_guest_claim_returns_none_for_anonymous_even_with_guest_token(client):
    create_guest_link(client)
    request = type("Request", (), {"user": type("User", (), {"is_authenticated": False})()})()
    request.session = client.session

    assert get_pending_guest_claim(request) is None
    assert GUEST_TOKEN_SESSION_KEY in client.session


def test_claim_guest_links_requires_authenticated_user():
    profile, _ = create_guest_identity()
    anonymous = type("Anonymous", (), {"is_authenticated": False})()

    with pytest.raises(ClaimUnavailableError):
        claim_guest_links(user=anonymous, profile_id=profile.pk)
    assert GuestProfile.objects.filter(pk=profile.pk).exists()


def test_claim_guest_links_rejects_expired_profile_without_changes():
    profile, raw_token = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code="Expired",
        destination_url="https://example.com/expired",
    )
    user = create_user()
    now = timezone.now()

    with pytest.raises(ClaimExpiredError):
        claim_guest_links(user=user, profile_id=profile.pk, now=now + timedelta(days=31))

    link.refresh_from_db()
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert raw_token


def test_claim_guest_links_rejects_second_claim_with_same_profile_id():
    profile, _ = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code="Once001",
        destination_url="https://example.com/once",
    )
    user = create_user()

    assert claim_guest_links(user=user, profile_id=profile.pk) == 1
    with pytest.raises(ClaimUnavailableError):
        claim_guest_links(user=user, profile_id=profile.pk)

    link.refresh_from_db()
    assert link.owner == user
    assert ShortURL.objects.count() == 1


def test_claim_service_rolls_back_when_cleanup_fails(client):
    profile, link = create_guest_link(client)
    user = create_user()

    with patch.object(GuestProfile, "delete", side_effect=RuntimeError("cleanup failed")):
        with pytest.raises(RuntimeError, match="cleanup failed"):
            claim_guest_links(user=user, profile_id=profile.pk)

    link.refresh_from_db()
    assert link.owner == profile.user
    assert GuestProfile.objects.filter(pk=profile.pk).exists()
    assert User.objects.filter(pk=profile.user_id).exists()
    assert ShortURL.objects.get(pk=link.pk).owner_id != user.pk


def test_pending_guest_claim_can_be_bound_from_request_helper(client):
    profile, raw_token = create_guest_identity()
    link = ShortURL.objects.create(
        owner=profile.user,
        short_code="Helper1",
        destination_url="https://example.com/helper",
    )
    user = create_user()
    request = type("Request", (), {"user": user, "session": client.session})()
    bind_guest_session(request, profile, raw_token)

    pending = get_pending_guest_claim(request)

    assert pending is not None
    assert pending.profile == profile
    assert pending.link_count == 1
    assert link.pk
    assert user.is_authenticated is True
