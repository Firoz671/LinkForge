"""Automated tests for the LinkForge URL shortener."""

import re
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.shortener.codes import (
    MAX_CODE_GENERATION_ATTEMPTS,
    SHORT_CODE_ALPHABET,
    SHORT_CODE_LENGTH,
    ShortCodeGenerationError,
    generate_short_code,
)
from apps.shortener.models import ShortURL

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
