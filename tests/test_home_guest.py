"""Tests for the guest-first homepage shortening workflow."""

import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.contrib.staticfiles import finders
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.guest import GUEST_TOKEN_SESSION_KEY, hash_guest_token
from apps.accounts.models import GuestProfile, RateLimitBucket
from apps.shortener.forms import GuestShortURLForm, ShortURLForm
from apps.shortener.models import ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Quartz-Meadow-58-Lantern"


def create_user(username="alice", email="alice@example.com"):
    return User.objects.create_user(
        username=username,
        email=email,
        password=PASSWORD,
    )


def create_link(owner, *, code="Reg0001", destination="https://example.com/registered"):
    return ShortURL.objects.create(
        owner=owner,
        destination_url=destination,
        short_code=code,
    )


def post_home(client, destination="https://example.com/from-home", *, follow=False, **extra):
    data = {"destination_url": destination}
    data.update(extra)
    return client.post(reverse("home"), data, follow=follow)


def extract_header(content):
    match = re.search(r"<header\b.*?</header>", content, re.DOTALL)
    assert match is not None
    return match.group(0)


def extract_anchor(content, href):
    match = re.search(rf'<a\b[^>]*\bhref="{re.escape(href)}"[^>]*>.*?</a>', content, re.DOTALL)
    assert match is not None
    return match.group(0)


# Homepage form rendering


def test_home_get_renders_guest_form_without_creating_guest_identity(client):
    response = client.get(reverse("home"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "home.html" in [template.name for template in response.templates]
    assert isinstance(response.context["form"], GuestShortURLForm)
    assert 'action="/"' in content
    assert 'method="post"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert 'name="destination_url"' in content
    assert 'id="id_destination_url"' in content
    assert 'for="id_destination_url"' in content
    assert "public address" in content
    assert 'data-pending-label="Creating short link..."' in content
    assert "<span data-submit-label>Shorten URL</span>" in content
    assert "View guest links" in content
    assert 'href="/links/"' in content
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert ShortURL.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0
    assert GUEST_TOKEN_SESSION_KEY not in client.session


def test_home_get_renders_account_form_for_authenticated_user(client):
    user = create_user()
    client.force_login(user)

    response = client.get(reverse("home"))
    content = response.content.decode()

    assert response.status_code == 200
    assert isinstance(response.context["form"], ShortURLForm)
    assert "Your link library is ready." in content
    assert "New links are saved to your account library." in content
    assert "View your links" in content
    assert 'href="/links/"' in content
    assert 'href="/dashboard/"' in content
    assert 'href="/accounts/login/"' not in content
    assert 'href="/accounts/register/"' not in content
    assert 'action="/"' in content
    assert 'name="destination_url"' in content


def test_home_rejects_unsupported_http_methods_without_side_effects(client):
    for method in ("put", "patch", "delete"):
        response = getattr(client, method)(
            reverse("home"),
            data={"destination_url": "https://example.com/blocked"},
        )
        assert response.status_code == 405, method

    assert ShortURL.objects.count() == 0
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0


# Anonymous homepage creation


def test_anonymous_home_submission_creates_guest_link_and_redirects_to_library(client, caplog):
    with patch("apps.shortener.models.generate_short_code", return_value="HomeG01"):
        response = post_home(client, "https://example.com/from-home", follow=True)

    content = response.content.decode()
    link = ShortURL.objects.get()
    profile = GuestProfile.objects.get()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert link.owner == profile.user
    assert link.owner.is_active is False
    assert link.owner.has_usable_password() is False
    assert link.destination_url == "https://example.com/from-home"
    assert link.short_code == "HomeG01"
    assert profile.token_hash == hash_guest_token(raw_token)
    assert raw_token != profile.token_hash
    assert profile.expires_at > timezone.now() + timedelta(days=29)
    assert client.session.get_expiry_age() > 29 * 24 * 60 * 60
    assert "Short link created: http://testserver/HomeG01" in content
    assert "https://example.com/from-home" in content
    assert 'data-copy-text="http://testserver/HomeG01"' in content
    assert 'aria-label="Copy short link /HomeG01"' in content
    assert raw_token not in content
    assert raw_token not in caplog.text
    assert raw_token not in str(list(get_messages(response.wsgi_request)))
    for bucket in RateLimitBucket.objects.all():
        assert raw_token not in bucket.key_hash
    assert "Copy" in content


def test_authenticated_home_submission_creates_link_for_account(client):
    user = create_user()
    client.force_login(user)

    with patch("apps.shortener.models.generate_short_code", return_value="AcctG01"):
        response = post_home(client, "http://127.0.0.1/internal", follow=True)

    content = response.content.decode()
    link = ShortURL.objects.get()

    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert link.owner == user
    assert link.destination_url == "http://127.0.0.1/internal"
    assert link.short_code == "AcctG01"
    assert GuestProfile.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0
    assert "Short link created: http://testserver/AcctG01" in content
    assert "https://example.com/registered" not in content


def test_authenticated_home_submission_never_falls_back_to_guest_session(client):
    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        guest_response = post_home(client, "https://example.com/guest-owned")
    assert guest_response.status_code == 302
    guest_profile = GuestProfile.objects.get()
    guest_link = ShortURL.objects.get(short_code="Guest01")
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    user = create_user()
    client.force_login(user)
    with patch("apps.shortener.models.generate_short_code", return_value="AcctG01"):
        account_response = post_home(client, "https://example.com/account-owned", follow=True)

    content = account_response.content.decode()
    account_link = ShortURL.objects.get(short_code="AcctG01")

    assert account_response.status_code == 200
    assert account_response.redirect_chain == [("/links/", 302)]
    assert account_link.owner == user
    assert guest_link.owner == guest_profile.user
    assert GuestProfile.objects.count() == 1
    assert "https://example.com/account-owned" in content
    assert "https://example.com/guest-owned" not in content
    assert raw_token not in content
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token


def test_guest_home_submission_refreshes_sliding_ttl_for_existing_guest(client):
    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        first = post_home(client, "https://example.com/first")
    assert first.status_code == 302
    profile = GuestProfile.objects.get()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    now = timezone.now()
    profile.last_seen_at = now - timedelta(days=10)
    profile.expires_at = now + timedelta(days=2)
    profile.save(update_fields=["last_seen_at", "expires_at"])
    session = client.session
    session.set_expiry(60)
    session.save()

    with patch("apps.shortener.models.generate_short_code", return_value="Guest02"):
        second = post_home(client, "https://example.com/second")

    profile.refresh_from_db()
    assert second.status_code == 302
    assert second["Location"] == "/links/"
    assert GuestProfile.objects.count() == 1
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert profile.last_seen_at >= now - timedelta(seconds=5)
    assert now + timedelta(days=29) < profile.expires_at < now + timedelta(days=31)
    assert client.session.get_expiry_age() > 29 * 24 * 60 * 60
    assert ShortURL.objects.filter(owner=profile.user).count() == 2


def test_expired_guest_submitting_home_form_gets_fresh_guest_identity(client):
    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        post_home(client, "https://example.com/first")
    old_profile = GuestProfile.objects.get()
    old_token = client.session[GUEST_TOKEN_SESSION_KEY]
    old_profile.expires_at = timezone.now() - timedelta(seconds=1)
    old_profile.save(update_fields=["expires_at"])

    with patch("apps.shortener.models.generate_short_code", return_value="Guest02"):
        response = post_home(client, "https://example.com/second")

    new_profile = GuestProfile.objects.exclude(pk=old_profile.pk).get()
    new_token = client.session[GUEST_TOKEN_SESSION_KEY]
    assert response.status_code == 302
    assert GuestProfile.objects.count() == 2
    assert new_token != old_token
    assert new_profile.token_hash == hash_guest_token(new_token)
    assert ShortURL.objects.get(short_code="Guest02").owner == new_profile.user
    assert old_token not in response.content.decode()


# Validation and accessible feedback


@pytest.mark.parametrize(
    ("destination", "expected_error"),
    [
        ("http://127.0.0.1/", "public hostname or IP address"),
        ("http://localhost/", "public hostname or IP address"),
        ("http://10.0.0.5/", "public hostname or IP address"),
        ("http://printer.local/", "public hostname or IP address"),
        ("https://[::ffff:192.168.1.5]/", "public hostname or IP address"),
        ("http://intranet/", "Enter a valid http:// or https:// URL."),
    ],
)
def test_home_submission_rejects_non_public_destinations_without_side_effects(
    client, destination, expected_error
):
    response = post_home(client, destination)
    content = response.content.decode()

    assert response.status_code == 200
    assert isinstance(response.context["form"], GuestShortURLForm)
    assert "destination_url" in response.context["form"].errors
    assert expected_error in content
    assert ShortURL.objects.count() == 0
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0
    assert GUEST_TOKEN_SESSION_KEY not in client.session


def test_invalid_home_submission_renders_accessible_error_summary_and_field_error(client):
    response = post_home(client, "ftp://example.com/file")
    content = response.content.decode()

    assert response.status_code == 200
    assert '"error-summary"' in content
    assert 'role="alert"' in content
    assert 'tabindex="-1"' in content
    assert "data-error-summary" in content
    assert "Please fix the errors below." in content
    assert 'href="#id_destination_url"' in content
    assert content.count('role="alert"') == 1

    input_match = re.search(r'<input\b[^>]*name="destination_url"[^>]*>', content)
    assert input_match is not None
    input_tag = input_match.group(0)
    assert 'aria-invalid="true"' in input_tag
    assert "is-invalid" in input_tag
    described_by = re.search(r'aria-describedby="([^"]*)"', input_tag)
    assert described_by is not None
    described_tokens = set(described_by.group(1).split())
    assert {"id_destination_url_helptext", "id_destination_url_error"} <= described_tokens
    assert 'id="id_destination_url_helptext"' in content
    assert 'id="id_destination_url_error"' in content
    assert re.search(
        r'<div\b[^>]*id="id_destination_url_error"[^>]*>.*?</div>',
        content,
        re.DOTALL,
    )


def test_blank_home_submission_renders_required_error_without_guest_identity(client):
    response = post_home(client, "")
    content = response.content.decode()

    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert "Enter a destination URL to shorten." in content
    assert "error-summary" in content
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert ShortURL.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0


def test_malicious_home_submission_is_escaped_in_form_errors(client):
    marker = "<script>alert('home')</script>"
    response = post_home(client, f"ftp://example.com/{marker}")
    content = response.content.decode()

    assert response.status_code == 200
    assert marker not in content
    assert "&lt;script&gt;alert(&#x27;home&#x27;)&lt;/script&gt;" in content
    assert GuestProfile.objects.count() == 0
    assert ShortURL.objects.count() == 0


def test_invalid_guest_home_submission_does_not_refresh_existing_guest_ttl(client):
    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        post_home(client, "https://example.com/first")
    profile = GuestProfile.objects.get()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    short_expiry = timezone.now() + timedelta(days=1)
    profile.expires_at = short_expiry
    profile.save(update_fields=["expires_at"])

    response = post_home(client, "http://127.0.0.1/private")

    profile.refresh_from_db()
    assert response.status_code == 200
    assert profile.expires_at == short_expiry
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token
    assert ShortURL.objects.filter(owner=profile.user).count() == 1


# Throttling and failure handling


def test_home_submission_respects_guest_session_rate_limit(client, settings):
    settings.GUEST_CREATE_SESSION_LIMIT = 1
    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        first = post_home(client, "https://example.com/once")
    assert first.status_code == 302
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    with patch("apps.shortener.models.generate_short_code", return_value="Guest02"):
        second = post_home(client, "https://example.com/twice")

    content = second.content.decode()
    assert second.status_code == 429
    assert int(second["Retry-After"]) > 0
    assert "too quickly" in content.lower()
    assert "too quickly" in second.context["form"].non_field_errors()[0].lower()
    assert "error-summary" in content
    assert raw_token not in content
    assert ShortURL.objects.count() == 1
    assert GuestProfile.objects.count() == 1
    assert User.objects.count() == 1
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token


def test_home_submission_respects_ip_rate_limit_before_creating_guest(client, settings):
    settings.GUEST_CREATE_IP_HOURLY_LIMIT = 1
    settings.GUEST_CREATE_IP_DAILY_LIMIT = 100
    other_client = Client()

    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        first = post_home(client, "https://example.com/once")
    with patch("apps.shortener.models.generate_short_code", return_value="Guest02"):
        second = post_home(other_client, "https://example.com/twice")

    assert first.status_code == 302
    assert second.status_code == 429
    assert int(second["Retry-After"]) > 0
    assert "too quickly" in second.content.decode().lower()
    assert ShortURL.objects.filter(short_code="Guest02").count() == 0
    assert GuestProfile.objects.count() == 1
    assert User.objects.count() == 1
    assert ShortURL.objects.count() == 1
    assert GUEST_TOKEN_SESSION_KEY not in other_client.session
    assert all("127.0.0.1" not in bucket.key_hash for bucket in RateLimitBucket.objects.all())


def test_home_submission_collision_failure_rolls_back_guest_and_shows_error(client, caplog):
    registered = create_user()
    create_link(registered, code="AAAAAAA")
    before_users = User.objects.count()

    with patch("apps.shortener.models.generate_short_code", return_value="AAAAAAA"):
        response = post_home(client, "https://example.com/new")

    content = response.content.decode()
    assert response.status_code == 200
    assert "destination_url" not in response.context["form"].errors
    assert (
        "couldn't generate a unique short link"
        in response.context["form"].non_field_errors()[0].lower()
    )
    assert "generate a unique short link" in content.lower()
    assert "error-summary" in content
    assert "data-error-summary" in content
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == before_users
    assert ShortURL.objects.count() == 1
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert "Short code generation failed for guest link creation" in caplog.text


# CSRF protection


def test_home_submission_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)

    response = post_home(csrf_client, "https://example.com/no-csrf")

    assert response.status_code == 403
    assert ShortURL.objects.count() == 0
    assert GuestProfile.objects.count() == 0
    assert User.objects.count() == 0
    assert RateLimitBucket.objects.count() == 0


def test_home_submission_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("home"))
    token = page.cookies["csrftoken"].value

    with patch("apps.shortener.models.generate_short_code", return_value="HomeCS1"):
        response = post_home(
            csrf_client,
            "https://example.com/with-csrf",
            csrfmiddlewaretoken=token,
        )

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert ShortURL.objects.filter(short_code="HomeCS1").exists()
    assert GuestProfile.objects.count() == 1


# Navigation, styling, and copy behavior


def test_guest_navigation_shows_links_entry_after_guest_creation(client):
    fresh_header = extract_header(client.get(reverse("home")).content.decode())
    assert 'href="/links/"' not in fresh_header

    with patch("apps.shortener.models.generate_short_code", return_value="Guest01"):
        follow = post_home(client, "https://example.com/from-home", follow=True)
    library_content = follow.content.decode()
    library_header = extract_header(library_content)
    links_anchor = extract_anchor(library_header, "/links/")
    opening_tag = links_anchor.split(">", 1)[0]
    assert ">Links</a>" in links_anchor
    assert 'class="nav-link active"' in opening_tag
    assert 'aria-current="page"' in opening_tag
    assert library_header.count('aria-current="page"') == 1

    home_header = extract_header(client.get(reverse("home")).content.decode())
    home_links_tag = extract_anchor(home_header, "/links/").split(">", 1)[0]
    assert 'class="nav-link"' in home_links_tag
    assert "aria-current" not in home_links_tag
    home_nav = re.search(r'<a\b[^>]*href="/"[^>]*>Home</a>', home_header)
    assert home_nav is not None
    assert 'aria-current="page"' in home_nav.group(0)


def test_home_shortener_has_responsive_layout_rules():
    css_path = finders.find("css/style.css")
    css = Path(css_path).read_text(encoding="utf-8")

    assert ".hero-shortener {" in css
    assert ".home-shortener__row {" in css
    assert ".home-shortener__field {" in css
    assert ".home-shortener__submit {" in css
    mobile_block = css.split("@media (max-width: 575.98px)", 1)[1]
    assert ".home-shortener__row" in mobile_block
    assert "flex-direction: column;" in mobile_block
    assert ".home-shortener__submit" in mobile_block
    assert "width: 100%;" in mobile_block


def test_home_form_preserves_shared_json_copy_to_clipboard_contract(client):
    with patch("apps.shortener.models.generate_short_code", return_value="CopyG01"):
        library = post_home(client, "https://example.com/copy", follow=True)
    content = library.content.decode()
    script = Path(finders.find("js/main.js")).read_text(encoding="utf-8")

    assert 'class="link-card__action link-card__copy"' in content
    assert 'type="button"' in content
    assert 'data-copy-text="http://testserver/CopyG01"' in content
    assert 'aria-label="Copy short link /CopyG01"' in content
    assert "<span data-copy-label>Copy</span>" in content
    assert 'querySelectorAll("[data-copy-text]")' in script
    assert "navigator.clipboard" in script


def test_success_flash_uses_status_role_on_guest_library(client):
    with patch("apps.shortener.models.generate_short_code", return_value="HomeMsg"):
        response = post_home(client, "https://example.com/message", follow=True)
    content = response.content.decode()

    assert response.status_code == 200
    assert "Short link created: http://testserver/HomeMsg" in content
    alerts = re.findall(r'<div\b[^>]*class="alert alert-success[^"]*"[^>]*>', content)
    assert len(alerts) == 1
    assert 'role="status"' in alerts[0]
