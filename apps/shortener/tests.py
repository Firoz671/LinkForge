"""Automated tests for the LinkForge URL shortener."""

import re
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.shortener.codes import (
    MAX_CODE_GENERATION_ATTEMPTS,
    SHORT_CODE_ALPHABET,
    SHORT_CODE_LENGTH,
    ShortCodeGenerationError,
    generate_short_code,
)
from apps.shortener.forms import ShortURLForm
from apps.shortener.models import Click, ShortURL
from apps.shortener.validators import (
    MAX_DESTINATION_URL_LENGTH,
    validate_destination_url,
)

pytestmark = pytest.mark.django_db

User = get_user_model()

DESTINATION = "https://example.com/articles/linkforge?ref=test#section"
PASSWORD = "Quartz-Meadow-58-Lantern"


def create_user(username="alice", email="alice@example.com"):
    return User.objects.create_user(
        username=username,
        email=email,
        password=PASSWORD,
    )


def login_user(client, username="alice"):
    user = create_user(username=username, email=f"{username}@example.com")
    client.force_login(user)
    return user


def create_link(owner, *, code="Ab12Cd9", destination=DESTINATION):
    return ShortURL.objects.create(
        owner=owner,
        destination_url=destination,
        short_code=code,
    )


# Short-code generation


def test_short_code_alphabet_is_case_sensitive_base62():
    assert SHORT_CODE_LENGTH == 7
    assert len(SHORT_CODE_ALPHABET) == 62
    assert len(set(SHORT_CODE_ALPHABET)) == 62
    assert set(SHORT_CODE_ALPHABET) == set(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    )


def test_generate_short_code_returns_seven_base62_characters():
    for _ in range(50):
        code = generate_short_code()

        assert len(code) == SHORT_CODE_LENGTH
        assert re.fullmatch(r"[A-Za-z0-9]{7}", code)
        assert all(character in SHORT_CODE_ALPHABET for character in code)


def test_generate_short_code_uses_django_secure_random_string():
    with patch("apps.shortener.codes.get_random_string", return_value="Ab12Cd9") as random_string:
        code = generate_short_code()

    assert code == "Ab12Cd9"
    random_string.assert_called_once_with(SHORT_CODE_LENGTH, allowed_chars=SHORT_CODE_ALPHABET)


# ShortURL model and manager


def test_create_short_url_persists_link_and_owner_relation():
    owner = create_user()

    with patch("apps.shortener.models.generate_short_code", return_value="Ab12Cd9"):
        link = ShortURL.objects.create_short_url(owner=owner, destination_url=DESTINATION)

    assert link.pk is not None
    assert link.owner == owner
    assert link.destination_url == DESTINATION
    assert link.short_code == "Ab12Cd9"
    assert link.created_at is not None
    assert link.updated_at is not None
    assert owner.short_urls.get(pk=link.pk) == link
    assert str(link) == f"Ab12Cd9 -> {DESTINATION}"


def test_short_url_fields_use_expected_limits_and_uniqueness():
    short_code_field = ShortURL._meta.get_field("short_code")
    destination_field = ShortURL._meta.get_field("destination_url")

    assert short_code_field.max_length == 7
    assert short_code_field.unique is True
    assert destination_field.max_length == 2048
    assert ShortURL._meta.ordering == ["-created_at"]


def test_create_short_url_retries_when_generated_code_already_exists():
    owner = create_user()
    create_link(owner, code="AAAAAAA")

    with patch(
        "apps.shortener.models.generate_short_code",
        side_effect=["AAAAAAA", "BBBBBBB"],
    ) as generator:
        link = ShortURL.objects.create_short_url(
            owner=owner, destination_url="https://example.org/new"
        )

    assert link.short_code == "BBBBBBB"
    assert link.destination_url == "https://example.org/new"
    assert generator.call_count == 2
    assert ShortURL.objects.count() == 2


def test_create_short_url_retries_after_integrity_error_outside_atomic():
    owner = create_user()
    real_create = ShortURL.objects.create
    calls = {"count": 0}

    def flaky_create(**kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise IntegrityError("UNIQUE constraint failed: shortener_shorturl.short_code")
        return real_create(**kwargs)

    with (
        patch(
            "apps.shortener.models.generate_short_code",
            side_effect=["AAAAAAA", "BBBBBBB"],
        ),
        patch.object(ShortURL.objects, "create", side_effect=flaky_create) as mocked,
    ):
        link = ShortURL.objects.create_short_url(owner=owner, destination_url=DESTINATION)

    assert link.short_code == "BBBBBBB"
    assert link.owner == owner
    assert mocked.call_count == 2
    assert calls["count"] == 2
    assert ShortURL.objects.filter(pk=link.pk).exists()
    # The connection is usable after the caught IntegrityError, proving the
    # failure was handled outside the atomic block.
    assert ShortURL.objects.count() == 1


def test_create_short_url_raises_after_all_codes_already_exist():
    owner = create_user()
    existing = create_link(owner, code="AAAAAAA")

    with patch("apps.shortener.models.generate_short_code", return_value="AAAAAAA") as generator:
        with pytest.raises(ShortCodeGenerationError):
            ShortURL.objects.create_short_url(
                owner=owner, destination_url="https://example.org/new"
            )

    assert generator.call_count == MAX_CODE_GENERATION_ATTEMPTS
    assert list(ShortURL.objects.all()) == [existing]


def test_create_short_url_raises_after_repeated_integrity_errors():
    owner = create_user()
    failure = IntegrityError("UNIQUE constraint failed: shortener_shorturl.short_code")

    with (
        patch(
            "apps.shortener.models.generate_short_code",
            side_effect=["AAAAAAA", "BBBBBBB", "CCCCCCC"] * 4,
        ) as generator,
        patch.object(ShortURL.objects, "create", side_effect=failure) as mocked,
    ):
        with pytest.raises(ShortCodeGenerationError) as exc_info:
            ShortURL.objects.create_short_url(owner=owner, destination_url=DESTINATION)

    assert isinstance(exc_info.value.__cause__, IntegrityError)
    assert generator.call_count == MAX_CODE_GENERATION_ATTEMPTS
    assert mocked.call_count == MAX_CODE_GENERATION_ATTEMPTS
    assert ShortURL.objects.count() == 0
    assert ShortURL.objects.filter(short_code="AAAAAAA").exists() is False


def test_short_code_is_unique_at_database_level():
    owner = create_user()
    create_link(owner, code="AAAAAAA")

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            create_link(owner, code="AAAAAAA")

    assert ShortURL.objects.filter(short_code="AAAAAAA").count() == 1


@pytest.mark.parametrize(
    "invalid_code",
    ["", "ABC", "AAAAAAA1", "abc-def", "abc_def", "abc def", "Ábcdefg"],
)
def test_short_code_model_validation_rejects_invalid_codes(invalid_code):
    link = ShortURL(
        owner=create_user(),
        destination_url=DESTINATION,
        short_code=invalid_code,
    )

    with pytest.raises(ValidationError) as exc_info:
        link.full_clean()

    assert "short_code" in exc_info.value.message_dict


def test_short_code_model_validation_accepts_valid_code():
    link = ShortURL(
        owner=create_user(),
        destination_url=DESTINATION,
        short_code="Ab12Cd9",
    )

    link.full_clean()


def test_deleting_owner_cascades_short_urls():
    owner = create_user()
    create_link(owner)

    owner.delete()

    assert ShortURL.objects.count() == 0


def test_short_urls_are_ordered_newest_first():
    owner = create_user()
    older = create_link(owner, code="OLD1234")
    newer = create_link(owner, code="NEW1234")
    now = timezone.now()
    ShortURL.objects.filter(pk=older.pk).update(created_at=now - timedelta(days=1))
    ShortURL.objects.filter(pk=newer.pk).update(created_at=now)

    assert list(ShortURL.objects.all()) == [newer, older]


def test_short_url_is_registered_in_admin():
    assert ShortURL in admin.site._registry
    model_admin = admin.site._registry[ShortURL]
    assert "created_at" in model_admin.readonly_fields
    assert "updated_at" in model_admin.readonly_fields
    assert "click_count" in model_admin.readonly_fields
    assert "click_count" in model_admin.list_display


# Destination URL validation

VALID_DESTINATION_URLS = [
    "https://example.com",
    "http://example.com",
    "https://example.com/path/to/page?x=1&y=two#section",
    "https://sub.domain.example.co.uk:8443/a/b",
    "http://localhost:8000/path",
    "http://127.0.0.1:8000/test",
    "https://[2001:db8::1]/path",
    "https://example.com/%D9%85?q=test%20ok",
    "https://münich.example/straße",
    "https://example.com/100%25",
    "HTTP://Example.com/Path",
    "https://example.com:65535/path",
    "https://does-not-exist.invalid/path",
]

INVALID_DESTINATION_URLS = [
    "",
    "   ",
    "example.com",
    "www.example.com/path",
    "//example.com/path",
    "/relative/path",
    "relative/path",
    "http://",
    "https:///path",
    "http:/example.com",
    "://example.com",
    "javascript:alert(1)",
    "JAVASCRIPT:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "ftp://example.com/file",
    "ftps://example.com/file",
    "mailto:user@example.com",
    "tel:+1234567890",
    "https://user:pass@example.com/",
    "https://user@example.com/",
    "https://user:@example.com/",
    "https://:pass@example.com/",
    "https://@example.com/",
    "https://example.com:99999/",
    "https://example.com:65536/",
    "https://example.com:abc/",
    "https://[::1/path",
    "https://exa mple.com/",
    " https://example.com/",
    "https://example.com/ ",
    "https://example.com/\npath",
    "https://example.com/\r\nX-Injected: 1",
    "https://example.com/\tpath",
    "https://example.com/\x00path",
    "https://example.com/\x1fpath",
    "https://example.com/\x7fpath",
    "https://example.com/\x85path",
    "https://example.com/\u00a0path",
    "https://example.com\\path",
    "https:\\\\evil.example",
    "https://example.com\\@evil.example/path",
    "https://example.com/%",
    "https://example.com/%2",
    "https://example.com/%zz",
    "https://example.com/100%",
    "https://example.com/?q=100%",
    "https://.example.com/",
    "https://example..com/",
]


@pytest.mark.parametrize("url", VALID_DESTINATION_URLS)
def test_validator_accepts_safe_http_and_https_urls(url):
    validate_destination_url(url)


@pytest.mark.parametrize("url", INVALID_DESTINATION_URLS)
def test_validator_rejects_invalid_or_unsafe_urls(url):
    with pytest.raises(ValidationError):
        validate_destination_url(url)


@pytest.mark.parametrize("value", [None, 123, b"https://example.com", ["https://example.com"]])
def test_validator_rejects_non_string_values(value):
    with pytest.raises(ValidationError):
        validate_destination_url(value)


def test_validator_accepts_url_at_exact_max_length():
    prefix = "https://example.com/"
    url = prefix + "a" * (MAX_DESTINATION_URL_LENGTH - len(prefix))

    assert len(url) == MAX_DESTINATION_URL_LENGTH
    validate_destination_url(url)


def test_validator_rejects_url_over_max_length():
    prefix = "https://example.com/"
    url = prefix + "a" * (MAX_DESTINATION_URL_LENGTH - len(prefix) + 1)

    assert len(url) == MAX_DESTINATION_URL_LENGTH + 1
    with pytest.raises(ValidationError) as exc_info:
        validate_destination_url(url)

    assert "2048" in exc_info.value.messages[0]


@pytest.mark.parametrize(
    ("url", "expected_message"),
    [
        ("ftp://example.com/file", "valid http:// or https:// URL"),
        ("https://example.com\\path", "control characters, whitespace, or backslashes"),
        ("https://example.com/\npath", "control characters, whitespace, or backslashes"),
        ("https://user:pass@example.com/", "username or password"),
        ("https://user@example.com/", "username or password"),
    ],
)
def test_validator_returns_clear_error_messages(url, expected_message):
    with pytest.raises(ValidationError) as exc_info:
        validate_destination_url(url)

    assert expected_message in exc_info.value.messages[0]


def test_validator_does_not_make_network_requests():
    with (
        patch("urllib.request.urlopen", side_effect=AssertionError("network access")),
        patch("socket.create_connection", side_effect=AssertionError("network access")),
    ):
        validate_destination_url("https://does-not-exist.invalid/path")


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "javascript:alert(1)",
        "https://user:pass@example.com/",
        "https://example.com\\path",
        "https://example.com/\npath",
        "https://example.com/%zz",
    ],
)
def test_model_full_clean_rejects_unsafe_destination_urls(url):
    link = ShortURL(
        owner=create_user(),
        destination_url=url,
        short_code="Ab12Cd9",
    )

    with pytest.raises(ValidationError) as exc_info:
        link.full_clean()

    assert "destination_url" in exc_info.value.message_dict


def test_model_full_clean_accepts_valid_destination_url():
    link = ShortURL(
        owner=create_user(),
        destination_url=DESTINATION,
        short_code="Ab12Cd9",
    )

    link.full_clean()


# Short-link redirection


def test_redirect_url_resolves():
    assert reverse("shortener:redirect", args=["Ab12Cd9"]) == "/Ab12Cd9"


def test_short_link_redirects_anonymously_with_302_and_no_store(client):
    owner = create_user()
    create_link(owner, code="Ab12Cd9", destination=DESTINATION)

    response = client.get("/Ab12Cd9")

    assert response.status_code == 302
    assert response["Location"] == DESTINATION
    assert response["Cache-Control"] == "no-store"
    assert "_auth_user_id" not in client.session


def test_short_link_redirects_to_http_destination(client):
    owner = create_user()
    create_link(owner, code="Plain12", destination="http://example.com/plain")

    response = client.get("/Plain12")

    assert response.status_code == 302
    assert response["Location"] == "http://example.com/plain"
    assert response["Cache-Control"] == "no-store"


def test_short_code_lookup_is_case_sensitive(client):
    owner = create_user()
    create_link(owner, code="Ab12Cd9", destination="https://example.com/mixed")
    create_link(owner, code="ab12cd9", destination="https://example.com/lower")

    mixed = client.get("/Ab12Cd9")
    lower = client.get("/ab12cd9")

    assert mixed.status_code == 302
    assert mixed["Location"] == "https://example.com/mixed"
    assert lower.status_code == 302
    assert lower["Location"] == "https://example.com/lower"


def test_short_code_with_wrong_case_returns_404(client):
    create_link(create_user(), code="Ab12Cd9")

    response = client.get("/ab12cd9")

    assert response.status_code == 404


def test_unknown_short_code_returns_404(client):
    response = client.get("/Zz99Zz9")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/Ab12Cd9/",
        "/Ab12Cd",
        "/Ab12Cd90",
        "/Ab12-Cd",
        "/Ab12_Cd",
        "/Ab12Cd9/extra",
    ],
)
def test_malformed_or_non_matching_paths_do_not_redirect(client, path):
    create_link(create_user(), code="Ab12Cd9")

    response = client.get(path)

    assert response.status_code == 404


def test_redirect_ignores_next_query_parameter(client):
    create_link(create_user(), code="Ab12Cd9", destination="https://example.com/landing")

    response = client.get("/Ab12Cd9?next=https://evil.example/phish")

    assert response.status_code == 302
    assert response["Location"] == "https://example.com/landing"


def test_head_request_returns_redirect_headers(client):
    create_link(create_user(), code="Ab12Cd9")

    response = client.head("/Ab12Cd9")

    assert response.status_code == 302
    assert response["Location"] == DESTINATION
    assert response["Cache-Control"] == "no-store"
    assert response.content == b""


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_unsafe_methods_are_rejected(client, method):
    create_link(create_user(), code="Ab12Cd9")

    response = getattr(client, method)("/Ab12Cd9")

    assert response.status_code == 405


@pytest.mark.parametrize(
    "tampered_destination",
    [
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "ftp://example.com/file",
        "https://user:pass@example.com/",
        "https://example.com\\path",
        "https://example.com/\npath",
        "HTTPS://example.com/%zz",
    ],
)
def test_tampered_invalid_destination_is_never_redirected(client, tampered_destination):
    link = create_link(create_user(), code="Ab12Cd9")
    ShortURL.objects.filter(pk=link.pk).update(destination_url=tampered_destination)

    response = client.get("/Ab12Cd9")

    assert response.status_code == 404
    assert "Location" not in response


def test_existing_routes_take_priority_over_short_links(client):
    assert client.get(reverse("home")).status_code == 200
    assert client.get(reverse("accounts:login")).status_code == 200
    assert client.get(reverse("accounts:register")).status_code == 200
    assert client.get("/admin/login/").status_code == 200


# URL creation and link list


def test_create_url_resolves():
    assert reverse("shortener:create") == "/links/new/"


def test_list_url_resolves():
    assert reverse("shortener:list") == "/links/"


def test_create_page_is_available_to_anonymous_guests(client):
    get_response = client.get(reverse("shortener:create"))
    post_response = client.post(
        reverse("shortener:create"),
        {"destination_url": "https://example.com/guest-allowed"},
    )

    assert get_response.status_code == 200
    assert "Shorten a URL." in get_response.content.decode()
    assert post_response.status_code == 302
    assert post_response["Location"] == "/links/"
    link = ShortURL.objects.get()
    assert link.destination_url == "https://example.com/guest-allowed"
    assert link.owner.is_active is False
    assert link.owner.has_usable_password() is False


def test_list_requires_login(client):
    response = client.get(reverse("shortener:list"))

    assert response.status_code == 302
    assert response["Location"] == "/accounts/login/?next=/links/"


def test_login_round_trip_returns_to_list_page(client):
    create_user(username="alice", email="alice@example.com")

    protected = client.get(reverse("shortener:list"))
    assert protected.status_code == 302
    login_url = protected["Location"]
    assert login_url == "/accounts/login/?next=/links/"

    login_page = client.get(login_url)
    assert 'name="next" value="/links/"' in login_page.content.decode()

    logged_in = client.post(
        login_url,
        {
            "username": "alice",
            "password": PASSWORD,
            "next": "/links/",
        },
    )
    assert logged_in.status_code == 302
    assert logged_in["Location"] == "/links/"

    page = client.get(logged_in["Location"])
    assert page.status_code == 200
    assert "Your short links." in page.content.decode()


def test_create_page_renders_form_for_authenticated_user(client):
    login_user(client)

    response = client.get(reverse("shortener:create"))
    content = response.content.decode()
    template_names = [template.name for template in response.templates]

    assert response.status_code == 200
    assert "shortener/link_form.html" in template_names
    assert "base.html" in template_names
    assert 'action="/links/new/"' in content
    assert 'name="destination_url"' in content
    assert 'type="url"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert "Shorten a URL." in content
    assert "Create short link" in content
    assert 'href="/links/"' in content
    assert "without visiting it" in content


def test_short_url_form_only_exposes_destination_url():
    form = ShortURLForm()

    assert list(form.fields) == ["destination_url"]


def test_valid_creation_creates_owned_link_and_redirects_to_list(client):
    user = login_user(client)

    with patch("apps.shortener.models.generate_short_code", return_value="Ab12Cd9"):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": "https://example.com/landing-page"},
            follow=True,
        )

    link = ShortURL.objects.get()
    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert link.owner == user
    assert link.destination_url == "https://example.com/landing-page"
    assert link.short_code == "Ab12Cd9"
    content = response.content.decode()
    assert "Short link created: http://testserver/Ab12Cd9" in content
    assert "alert-success" in content
    assert "http://testserver/Ab12Cd9" in content
    assert "https://example.com/landing-page" in content

    redirect_response = client.get("/Ab12Cd9")
    assert redirect_response.status_code == 302
    assert redirect_response["Location"] == "https://example.com/landing-page"


def test_creation_ignores_posted_owner_and_short_code(client):
    alice = login_user(client)
    bob = create_user(username="bob", email="bob@example.com")

    with patch("apps.shortener.models.generate_short_code", return_value="Ab12Cd9"):
        response = client.post(
            reverse("shortener:create"),
            {
                "destination_url": "https://example.com/owned",
                "owner": bob.pk,
                "short_code": "HACKED1",
                "click_count": 999,
            },
        )

    link = ShortURL.objects.get()
    assert response.status_code == 302
    assert link.owner == alice
    assert link.short_code == "Ab12Cd9"
    assert bob.short_urls.count() == 0


def test_creation_strips_surrounding_whitespace(client):
    login_user(client)

    with patch("apps.shortener.models.generate_short_code", return_value="Ab12Cd9"):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": "  https://example.com/trimmed  "},
        )

    assert response.status_code == 302
    assert ShortURL.objects.get().destination_url == "https://example.com/trimmed"


def test_duplicate_destinations_receive_distinct_codes(client):
    login_user(client)

    with patch(
        "apps.shortener.models.generate_short_code",
        side_effect=["AAAAAAA", "BBBBBBB"],
    ):
        first = client.post(
            reverse("shortener:create"),
            {"destination_url": "https://example.com/repeated"},
        )
        second = client.post(
            reverse("shortener:create"),
            {"destination_url": "https://example.com/repeated"},
        )

    assert first.status_code == 302
    assert second.status_code == 302
    assert sorted(ShortURL.objects.values_list("short_code", flat=True)) == [
        "AAAAAAA",
        "BBBBBBB",
    ]
    assert ShortURL.objects.filter(destination_url="https://example.com/repeated").count() == 2


@pytest.mark.parametrize(
    "invalid_url",
    [
        "",
        "example.com/no-scheme",
        "//evil.example/protocol-relative",
        "ftp://example.com/file",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "https://user:pass@example.com/",
        "https://example.com\\backslash",
        "https://example.com/\ncontrol",
        "https://example.com/%zz",
        "https://example.com/" + "a" * MAX_DESTINATION_URL_LENGTH,
    ],
)
def test_invalid_destinations_are_rejected(client, invalid_url):
    login_user(client)

    response = client.post(
        reverse("shortener:create"),
        {"destination_url": invalid_url},
    )

    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert ShortURL.objects.count() == 0
    assert "is-invalid" in response.content.decode()


def test_creation_requires_destination_url(client):
    login_user(client)

    response = client.post(reverse("shortener:create"), {})

    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert "Enter a destination URL to shorten." in response.content.decode()
    assert ShortURL.objects.count() == 0


def test_collision_exhaustion_shows_form_error_without_creating_link(client, caplog):
    owner = login_user(client)
    create_link(owner, code="AAAAAAA")

    with patch("apps.shortener.models.generate_short_code", return_value="AAAAAAA"):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": "https://example.com/new"},
        )

    assert response.status_code == 200
    form = response.context["form"]
    assert "couldn't generate a unique short link" in form.non_field_errors()[0].lower()
    content = response.content.decode().lower()
    assert "generate a unique short link" in content
    assert "auth-alert" in content
    assert ShortURL.objects.count() == 1
    assert "Short code generation failed" in caplog.text


def test_creation_post_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(create_user(username="alice", email="alice@example.com"))

    response = csrf_client.post(
        reverse("shortener:create"),
        {"destination_url": "https://example.com/no-csrf"},
    )

    assert response.status_code == 403
    assert ShortURL.objects.count() == 0


def test_creation_post_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(create_user(username="alice", email="alice@example.com"))
    page = csrf_client.get(reverse("shortener:create"))
    token = page.cookies["csrftoken"].value

    with patch("apps.shortener.models.generate_short_code", return_value="Ab12Cd9"):
        response = csrf_client.post(
            reverse("shortener:create"),
            {
                "destination_url": "https://example.com/with-csrf",
                "csrfmiddlewaretoken": token,
            },
        )

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert ShortURL.objects.filter(short_code="Ab12Cd9").exists()


def test_list_shows_only_owners_links_newest_first(client):
    alice = login_user(client)
    bob = create_user(username="bob", email="bob@example.com")
    older = create_link(
        alice,
        code="OLD1234",
        destination="https://example.com/alice-older",
    )
    newer = create_link(
        alice,
        code="NEW1234",
        destination="https://example.com/alice-newer",
    )
    create_link(
        bob,
        code="BOB1234",
        destination="https://example.com/bob-private",
    )
    now = timezone.now()
    ShortURL.objects.filter(pk=older.pk).update(created_at=now - timedelta(days=1))
    ShortURL.objects.filter(pk=newer.pk).update(created_at=now)

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()
    template_names = [template.name for template in response.templates]

    assert response.status_code == 200
    assert "shortener/link_list.html" in template_names
    assert "base.html" in template_names
    assert list(response.context["links"]) == [newer, older]
    assert "http://testserver/NEW1234" in content
    assert "http://testserver/OLD1234" in content
    assert 'href="/NEW1234"' in content
    assert "https://example.com/alice-newer" in content
    assert "https://example.com/alice-older" in content
    assert content.index("https://example.com/alice-newer") < content.index(
        "https://example.com/alice-older"
    )
    assert "BOB1234" not in content
    assert "https://example.com/bob-private" not in content


def test_list_empty_state_links_to_creation(client):
    login_user(client)

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert list(response.context["links"]) == []
    assert "No short links yet." in content
    assert 'href="/links/new/"' in content
    assert "Create your first short link" in content


def test_list_escapes_user_controlled_destination(client):
    owner = login_user(client)
    create_link(
        owner,
        code="Ab12Cd9",
        destination="https://example.com/?q=<script>alert(1)</script>",
    )

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content


# Click tracking


def test_short_url_click_count_defaults_to_zero():
    link = create_link(create_user())
    field = ShortURL._meta.get_field("click_count")

    assert link.click_count == 0
    assert field.default == 0


def test_click_model_links_to_short_url_with_aware_timestamp():
    link = create_link(create_user())

    click = Click.objects.create(short_url=link)

    assert click.short_url == link
    assert click.short_url_id == link.pk
    assert click.clicked_at is not None
    assert timezone.is_aware(click.clicked_at)
    assert str(click) == f"Click on {link.short_code} at {click.clicked_at}"


def test_click_is_registered_in_admin_as_read_only():
    assert Click in admin.site._registry
    model_admin = admin.site._registry[Click]

    assert set(model_admin.readonly_fields) == {"short_url", "clicked_at"}
    assert model_admin.has_add_permission(None) is False
    assert model_admin.has_change_permission(None) is False
    assert model_admin.has_delete_permission(None) is False


def test_get_redirect_records_click_and_increments_count(client):
    link = create_link(create_user(), code="Ab12Cd9")

    response = client.get("/Ab12Cd9")

    link.refresh_from_db()
    click = Click.objects.get(short_url=link)
    assert response.status_code == 302
    assert response["Location"] == DESTINATION
    assert response["Cache-Control"] == "no-store"
    assert link.click_count == 1
    assert click.short_url_id == link.pk
    assert timezone.is_aware(click.clicked_at)


def test_repeated_get_redirects_accumulate_clicks_and_click_records(client):
    link = create_link(create_user(), code="Ab12Cd9")

    for _ in range(3):
        response = client.get("/Ab12Cd9")
        assert response.status_code == 302

    link.refresh_from_db()
    assert link.click_count == 3
    assert link.clicks.count() == 3
    assert Click.objects.count() == 3


def test_click_counts_are_isolated_per_link(client):
    owner = create_user()
    first = create_link(owner, code="FIRST12")
    second = create_link(owner, code="SECND12")

    client.get("/FIRST12")
    client.get("/FIRST12")
    client.get("/SECND12")

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.click_count == 2
    assert second.click_count == 1
    assert first.clicks.count() == 2
    assert second.clicks.count() == 1


def test_head_redirect_does_not_increment_clicks(client):
    link = create_link(create_user(), code="Ab12Cd9")

    response = client.head("/Ab12Cd9")

    link.refresh_from_db()
    assert response.status_code == 302
    assert response["Location"] == DESTINATION
    assert response["Cache-Control"] == "no-store"
    assert link.click_count == 0
    assert Click.objects.count() == 0

    client.get("/Ab12Cd9")
    link.refresh_from_db()
    assert link.click_count == 1
    assert Click.objects.count() == 1


def test_unsafe_methods_do_not_increment_clicks(client):
    link = create_link(create_user(), code="Ab12Cd9")

    response = client.post("/Ab12Cd9")

    link.refresh_from_db()
    assert response.status_code == 405
    assert link.click_count == 0
    assert Click.objects.count() == 0


def test_unknown_or_malformed_paths_do_not_record_clicks(client):
    assert client.get("/Zz99Zz9").status_code == 404
    assert client.get("/Ab12Cd9/").status_code == 404
    assert Click.objects.count() == 0


def test_invalid_stored_destination_does_not_record_click(client):
    link = create_link(create_user(), code="Ab12Cd9")
    ShortURL.objects.filter(pk=link.pk).update(destination_url="javascript:alert(1)")

    response = client.get("/Ab12Cd9")

    link.refresh_from_db()
    assert response.status_code == 404
    assert link.click_count == 0
    assert Click.objects.count() == 0


def test_record_click_uses_f_expression_for_stale_instances():
    link = create_link(create_user(), code="Ab12Cd9")
    first_copy = ShortURL.objects.get(pk=link.pk)
    second_copy = ShortURL.objects.get(pk=link.pk)

    first_copy.record_click()
    second_copy.record_click()

    link.refresh_from_db()
    assert link.click_count == 2
    assert Click.objects.count() == 2


def test_record_click_rolls_back_if_click_insert_fails():
    link = create_link(create_user(), code="Ab12Cd9")

    with patch(
        "apps.shortener.models.Click.objects.create",
        side_effect=RuntimeError("insert failed"),
    ):
        with pytest.raises(RuntimeError, match="insert failed"):
            link.record_click()

    link.refresh_from_db()
    assert link.click_count == 0
    assert Click.objects.count() == 0


def test_record_click_rolls_back_click_row_if_counter_update_fails():
    link = create_link(create_user(), code="Ab12Cd9")

    with patch.object(
        ShortURL.objects,
        "filter",
        side_effect=RuntimeError("update failed"),
    ):
        with pytest.raises(RuntimeError, match="update failed"):
            link.record_click()

    link.refresh_from_db()
    assert link.click_count == 0
    assert Click.objects.count() == 0


def test_list_displays_click_counts(client):
    owner = login_user(client)
    create_link(owner, code="Ab12Cd9")

    initial = client.get(reverse("shortener:list"))
    assert "0 clicks" in initial.content.decode()

    client.get("/Ab12Cd9")
    once = client.get(reverse("shortener:list"))
    assert "1 click" in once.content.decode()
    assert "1 clicks" not in once.content.decode()

    client.get("/Ab12Cd9")
    twice = client.get(reverse("shortener:list"))
    assert "2 clicks" in twice.content.decode()


def test_deleting_short_url_cascades_clicks():
    link = create_link(create_user(), code="Ab12Cd9")
    link.record_click()
    link.record_click()
    assert Click.objects.count() == 2

    link.delete()

    assert Click.objects.count() == 0


def test_clicks_are_ordered_newest_first():
    link = create_link(create_user(), code="Ab12Cd9")
    older = Click.objects.create(short_url=link)
    newer = Click.objects.create(short_url=link)
    now = timezone.now()
    Click.objects.filter(pk=older.pk).update(clicked_at=now - timedelta(minutes=5))
    Click.objects.filter(pk=newer.pk).update(clicked_at=now)

    assert list(link.clicks.all()) == [newer, older]


# Owner editing


def test_edit_url_resolves():
    assert reverse("shortener:edit", args=[42]) == "/links/42/edit/"


def test_edit_requires_login(client):
    link = create_link(create_user())
    edit_url = reverse("shortener:edit", args=[link.pk])
    expected_login = f"/accounts/login/?next={edit_url}"

    get_response = client.get(edit_url)
    post_response = client.post(
        edit_url,
        {"destination_url": "https://example.com/hijacked"},
    )

    assert get_response.status_code == 302
    assert get_response["Location"] == expected_login
    assert post_response.status_code == 302
    assert post_response["Location"] == expected_login
    link.refresh_from_db()
    assert link.destination_url == DESTINATION


def test_edit_page_shows_current_destination_and_short_link(client):
    owner = login_user(client)
    link = create_link(owner, code="Ab12Cd9")

    response = client.get(reverse("shortener:edit", args=[link.pk]))
    content = response.content.decode()
    template_names = [template.name for template in response.templates]
    form = response.context["form"]

    assert response.status_code == 200
    assert "shortener/link_form.html" in template_names
    assert "base.html" in template_names
    assert list(form.fields) == ["destination_url"]
    assert form["destination_url"].value() == DESTINATION
    assert f'action="/links/{link.pk}/edit/"' in content
    assert f'value="{DESTINATION}"' in content
    assert "Edit short link" in content
    assert "Edit destination." in content
    assert "The short code and click count stay" in content
    assert "http://testserver/Ab12Cd9" in content
    assert 'href="/Ab12Cd9"' in content
    assert "Save destination" in content
    assert "Create short link" not in content
    assert 'href="/links/"' in content
    assert 'name="csrfmiddlewaretoken"' in content


def test_owner_can_update_destination_and_preserves_link_metadata(client):
    owner = login_user(client)
    link = create_link(owner, code="Ab12Cd9", destination="https://example.com/old")
    link.record_click()
    original_created_at = link.created_at
    old_updated_at = timezone.now() - timedelta(days=1)
    ShortURL.objects.filter(pk=link.pk).update(updated_at=old_updated_at)

    response = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": "https://example.com/new"},
        follow=True,
    )

    link.refresh_from_db()
    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert "alert-success" in content
    assert "Destination updated for /Ab12Cd9." in content
    assert "https://example.com/new" in content
    assert link.destination_url == "https://example.com/new"
    assert link.short_code == "Ab12Cd9"
    assert link.owner == owner
    assert link.click_count == 1
    assert Click.objects.filter(short_url=link).count() == 1
    assert link.created_at == original_created_at
    assert link.updated_at > old_updated_at

    redirect_response = client.get("/Ab12Cd9")
    assert redirect_response.status_code == 302
    assert redirect_response["Location"] == "https://example.com/new"
    link.refresh_from_db()
    assert link.click_count == 2


def test_edit_strips_surrounding_whitespace(client):
    owner = login_user(client)
    link = create_link(owner)

    response = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": "  https://example.com/trimmed  "},
    )

    link.refresh_from_db()
    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert link.destination_url == "https://example.com/trimmed"


@pytest.mark.parametrize(
    "invalid_url",
    [
        "",
        "example.com/no-scheme",
        "javascript:alert(1)",
        "ftp://example.com/file",
        "https://user:pass@example.com/",
        "https://example.com\\path",
        "https://example.com/\npath",
        "https://example.com/" + "a" * MAX_DESTINATION_URL_LENGTH,
    ],
)
def test_edit_rejects_invalid_destination_without_modifying_link(client, invalid_url):
    owner = login_user(client)
    link = create_link(
        owner,
        code="Ab12Cd9",
        destination="https://example.com/original",
    )
    old_updated_at = link.updated_at

    response = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": invalid_url},
    )

    link.refresh_from_db()
    content = response.content.decode()
    assert response.status_code == 200
    assert "destination_url" in response.context["form"].errors
    assert "is-invalid" in content
    assert link.destination_url == "https://example.com/original"
    assert link.updated_at == old_updated_at


def test_other_users_link_returns_404_on_edit_get_and_post(client):
    bob = create_user(username="bob", email="bob@example.com")
    link = create_link(
        bob,
        code="BOB1234",
        destination="https://example.com/bob-original",
    )
    login_user(client)
    edit_url = reverse("shortener:edit", args=[link.pk])

    get_response = client.get(edit_url)
    post_response = client.post(
        edit_url,
        {"destination_url": "https://evil.example/hijack"},
    )

    link.refresh_from_db()
    assert get_response.status_code == 404
    assert post_response.status_code == 404
    assert link.destination_url == "https://example.com/bob-original"
    assert link.short_code == "BOB1234"
    assert link.owner == bob


def test_edit_nonexistent_link_returns_404(client):
    login_user(client)
    missing_url = reverse("shortener:edit", args=[999999])

    get_response = client.get(missing_url)
    post_response = client.post(
        missing_url,
        {"destination_url": "https://example.com/missing"},
    )

    assert get_response.status_code == 404
    assert post_response.status_code == 404
    assert ShortURL.objects.count() == 0


def test_edit_ignores_posted_owner_short_code_and_click_count(client):
    alice = login_user(client)
    bob = create_user(username="bob", email="bob@example.com")
    link = create_link(
        alice,
        code="Ab12Cd9",
        destination="https://example.com/original",
    )
    original_created_at = link.created_at

    response = client.post(
        reverse("shortener:edit", args=[link.pk]),
        {
            "destination_url": "https://example.com/updated",
            "owner": bob.pk,
            "short_code": "HACKED1",
            "click_count": 999,
            "created_at": "2000-01-01T00:00:00Z",
        },
    )

    link.refresh_from_db()
    assert response.status_code == 302
    assert link.destination_url == "https://example.com/updated"
    assert link.owner == alice
    assert link.short_code == "Ab12Cd9"
    assert link.click_count == 0
    assert link.created_at == original_created_at
    assert bob.short_urls.count() == 0


def test_edit_post_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)
    owner = create_user(username="alice", email="alice@example.com")
    link = create_link(
        owner,
        code="Ab12Cd9",
        destination="https://example.com/original",
    )
    csrf_client.force_login(owner)

    response = csrf_client.post(
        reverse("shortener:edit", args=[link.pk]),
        {"destination_url": "https://example.com/no-csrf"},
    )

    link.refresh_from_db()
    assert response.status_code == 403
    assert link.destination_url == "https://example.com/original"


def test_edit_post_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    owner = create_user(username="alice", email="alice@example.com")
    link = create_link(
        owner,
        code="Ab12Cd9",
        destination="https://example.com/original",
    )
    csrf_client.force_login(owner)
    edit_url = reverse("shortener:edit", args=[link.pk])
    page = csrf_client.get(edit_url)
    token = page.cookies["csrftoken"].value

    response = csrf_client.post(
        edit_url,
        {
            "destination_url": "https://example.com/with-csrf",
            "csrfmiddlewaretoken": token,
        },
    )

    link.refresh_from_db()
    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert link.destination_url == "https://example.com/with-csrf"


def test_list_shows_edit_action_only_for_owners_links(client):
    alice = login_user(client)
    own_link = create_link(alice, code="OWN1234")
    bob = create_user(username="bob", email="bob@example.com")
    bob_link = create_link(bob, code="BOB1234")

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert f'href="/links/{own_link.pk}/edit/"' in content
    assert f'href="/links/{bob_link.pk}/edit/"' not in content


# Owner deletion


def test_delete_url_resolves():
    assert reverse("shortener:delete", args=[42]) == "/links/42/delete/"


def test_delete_requires_login(client):
    link = create_link(create_user(), code="Ab12Cd9")
    link.record_click()
    delete_url = reverse("shortener:delete", args=[link.pk])
    expected_login = f"/accounts/login/?next={delete_url}"

    get_response = client.get(delete_url)
    post_response = client.post(delete_url)

    assert get_response.status_code == 302
    assert get_response["Location"] == expected_login
    assert post_response.status_code == 302
    assert post_response["Location"] == expected_login
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert Click.objects.filter(short_url=link).count() == 1


def test_delete_confirmation_page_does_not_delete(client):
    owner = login_user(client)
    link = create_link(owner, code="Ab12Cd9")
    link.record_click()
    link.record_click()

    response = client.get(reverse("shortener:delete", args=[link.pk]))
    content = response.content.decode()
    template_names = [template.name for template in response.templates]

    assert response.status_code == 200
    assert "shortener/link_confirm_delete.html" in template_names
    assert "base.html" in template_names
    assert response.context["link"] == link
    assert "Delete short link" in content
    assert "Delete this link?" in content
    assert "This permanently removes the short link and its recorded click history." in content
    assert "http://testserver/Ab12Cd9" in content
    assert DESTINATION in content
    assert "2 recorded clicks" in content
    assert f'action="/links/{link.pk}/delete/"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert 'href="/links/"' in content
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert Click.objects.filter(short_url=link).count() == 2


def test_owner_can_delete_link_and_clicks_cascade(client):
    owner = login_user(client)
    link = create_link(owner, code="Ab12Cd9", destination="https://example.com/doomed")
    link.record_click()
    link.record_click()
    delete_url = reverse("shortener:delete", args=[link.pk])

    response = client.post(delete_url, follow=True)

    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert "alert-success" in content
    assert "Short link /Ab12Cd9 deleted." in content
    assert "No short links yet." in content
    assert "https://example.com/doomed" not in content
    assert not ShortURL.objects.filter(pk=link.pk).exists()
    assert Click.objects.count() == 0
    assert client.get("/Ab12Cd9").status_code == 404


def test_delete_only_removes_the_selected_owned_link(client):
    owner = login_user(client)
    kept = create_link(owner, code="KEEP123", destination="https://example.com/kept")
    doomed = create_link(owner, code="GONE123", destination="https://example.com/doomed")
    kept.record_click()
    doomed.record_click()

    response = client.post(reverse("shortener:delete", args=[doomed.pk]))

    assert response.status_code == 302
    assert list(ShortURL.objects.all()) == [kept]
    assert Click.objects.filter(short_url=kept).count() == 1
    assert Click.objects.filter(short_url=doomed).count() == 0
    redirect_response = client.get("/KEEP123")
    assert redirect_response.status_code == 302
    assert redirect_response["Location"] == "https://example.com/kept"


def test_other_users_link_returns_404_on_delete_get_and_post(client):
    bob = create_user(username="bob", email="bob@example.com")
    link = create_link(
        bob,
        code="BOB1234",
        destination="https://example.com/bob-kept",
    )
    link.record_click()
    login_user(client)
    delete_url = reverse("shortener:delete", args=[link.pk])

    get_response = client.get(delete_url)
    post_response = client.post(delete_url)

    assert get_response.status_code == 404
    assert post_response.status_code == 404
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert Click.objects.filter(short_url=link).count() == 1
    link.refresh_from_db()
    assert link.destination_url == "https://example.com/bob-kept"
    assert link.owner == bob


def test_delete_nonexistent_link_returns_404(client):
    login_user(client)
    missing_url = reverse("shortener:delete", args=[999999])

    get_response = client.get(missing_url)
    post_response = client.post(missing_url)

    assert get_response.status_code == 404
    assert post_response.status_code == 404
    assert ShortURL.objects.count() == 0


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_delete_rejects_methods_other_than_get_and_post(client, method):
    owner = login_user(client)
    link = create_link(owner)
    delete_url = reverse("shortener:delete", args=[link.pk])

    response = getattr(client, method)(delete_url)

    assert response.status_code == 405
    assert ShortURL.objects.filter(pk=link.pk).exists()


def test_delete_post_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)
    owner = create_user(username="alice", email="alice@example.com")
    link = create_link(owner, code="Ab12Cd9")
    link.record_click()
    csrf_client.force_login(owner)

    response = csrf_client.post(reverse("shortener:delete", args=[link.pk]))

    assert response.status_code == 403
    assert ShortURL.objects.filter(pk=link.pk).exists()
    assert Click.objects.filter(short_url=link).count() == 1


def test_delete_post_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    owner = create_user(username="alice", email="alice@example.com")
    link = create_link(owner, code="Ab12Cd9")
    csrf_client.force_login(owner)
    delete_url = reverse("shortener:delete", args=[link.pk])
    page = csrf_client.get(delete_url)
    token = page.cookies["csrftoken"].value

    response = csrf_client.post(
        delete_url,
        {"csrfmiddlewaretoken": token},
    )

    assert response.status_code == 302
    assert response["Location"] == "/links/"
    assert not ShortURL.objects.filter(pk=link.pk).exists()


def test_delete_confirmation_escapes_user_controlled_destination(client):
    owner = login_user(client)
    link = create_link(
        owner,
        code="Ab12Cd9",
        destination="https://example.com/?q=<script>alert(1)</script>",
    )

    response = client.get(reverse("shortener:delete", args=[link.pk]))
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content


def test_list_shows_delete_action_only_for_owners_links(client):
    alice = login_user(client)
    own_link = create_link(alice, code="OWN1234")
    bob = create_user(username="bob", email="bob@example.com")
    bob_link = create_link(bob, code="BOB1234")

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert f'href="/links/{own_link.pk}/delete/"' in content
    assert f'href="/links/{bob_link.pk}/delete/"' not in content


# UI integration


def extract_nav_header(client, url):
    response = client.get(url)
    assert response.status_code == 200
    match = re.search(r"<header\b.*?</header>", response.content.decode(), re.DOTALL)
    assert match is not None
    return match.group(0)


def find_header_anchor(header, href, text=None):
    pattern = rf'<a\b[^>]*\bhref="{re.escape(href)}"[^>]*>.*?</a>'
    for match in re.finditer(pattern, header, re.DOTALL):
        anchor = match.group(0)
        if text is None or anchor.endswith(f">{text}</a>"):
            return anchor
    raise AssertionError(f"Expected a header link to {href} with text {text}")


def test_authenticated_navigation_marks_links_active_across_shortener_pages(client):
    owner = login_user(client)
    link = create_link(owner, code="Ab12Cd9")
    pages = [
        reverse("shortener:list"),
        reverse("shortener:create"),
        reverse("shortener:edit", args=[link.pk]),
        reverse("shortener:delete", args=[link.pk]),
    ]

    for page_url in pages:
        header = extract_nav_header(client, page_url)
        anchor = find_header_anchor(header, "/links/")
        opening_tag = anchor.split(">", 1)[0]

        assert ">Links</a>" in anchor
        assert 'class="nav-link active"' in opening_tag
        assert 'aria-current="page"' in opening_tag
        assert header.count('aria-current="page"') == 1


def test_authenticated_navigation_does_not_mark_links_active_on_home_or_profile(client):
    login_user(client)

    home_header = extract_nav_header(client, reverse("home"))
    home_links = find_header_anchor(home_header, "/links/").split(">", 1)[0]
    assert 'class="nav-link"' in home_links
    assert "aria-current" not in home_links
    home_active = find_header_anchor(home_header, "/", text="Home").split(">", 1)[0]
    assert 'aria-current="page"' in home_active
    assert home_header.count('aria-current="page"') == 1

    profile_header = extract_nav_header(client, reverse("accounts:profile"))
    profile_links = find_header_anchor(profile_header, "/links/").split(">", 1)[0]
    assert 'class="nav-link"' in profile_links
    assert "aria-current" not in profile_links
    profile_active = find_header_anchor(profile_header, "/accounts/profile/").split(">", 1)[0]
    assert 'aria-current="page"' in profile_active
    assert profile_header.count('aria-current="page"') == 1


def test_anonymous_navigation_does_not_show_links_entry(client):
    header = extract_nav_header(client, reverse("home"))

    assert "/links/" not in header
    assert ">Links</a>" not in header
    home_active = find_header_anchor(header, "/", text="Home").split(">", 1)[0]
    assert 'class="nav-link active"' in home_active
    assert 'aria-current="page"' in home_active


def test_profile_page_links_to_shortener_tools(client):
    login_user(client)

    response = client.get(reverse("accounts:profile"))
    content = response.content.decode()

    assert response.status_code == 200
    assert 'href="/dashboard/"' in content
    assert 'href="/links/new/"' in content
    assert 'href="/links/"' in content
    assert "Your link tools are ready." in content
    assert "Open dashboard" in content
    assert "Shorten a URL" in content
    assert "View your links" in content
    assert "follow click counts and trends" in content
    assert "Detailed analytics are coming in a future phase." not in content
    assert "Link creation and click analytics are coming" not in content


def test_list_shows_copy_button_for_short_link(client):
    owner = login_user(client)
    create_link(owner, code="Ab12Cd9")

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert 'class="link-card__action link-card__copy"' in content
    assert 'data-copy-text="http://testserver/Ab12Cd9"' in content
    assert 'aria-label="Copy short link /Ab12Cd9"' in content
    assert "data-copy-label>Copy</span>" in content
    assert 'id="icon-copy"' in content
