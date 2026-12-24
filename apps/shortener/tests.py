"""Automated tests for the LinkForge URL shortener."""

import re
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.shortener.codes import (
    MAX_CODE_GENERATION_ATTEMPTS,
    SHORT_CODE_ALPHABET,
    SHORT_CODE_LENGTH,
    ShortCodeGenerationError,
    generate_short_code,
)
from apps.shortener.models import ShortURL
from apps.shortener.validators import (
    MAX_DESTINATION_URL_LENGTH,
    validate_destination_url,
)

pytestmark = pytest.mark.django_db

User = get_user_model()

DESTINATION = "https://example.com/articles/linkforge?ref=test#section"


def create_user(username="alice", email="alice@example.com"):
    return User.objects.create_user(
        username=username,
        email=email,
        password="Quartz-Meadow-58-Lantern",
    )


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
