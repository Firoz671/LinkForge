"""Tests for guest-safe destination URL validation."""

from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError

from apps.shortener.validators import (
    CREDENTIALS_MESSAGE,
    INVALID_DESTINATION_MESSAGE,
    MAX_DESTINATION_URL_LENGTH,
    PUBLIC_HOST_MESSAGE,
    TOO_LONG_MESSAGE,
    UNSAFE_CHARACTERS_MESSAGE,
    validate_destination_url,
    validate_public_destination_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "https://example.com/path?query=1#section",
        "http://subdomain.example.org:8080/path",
        "https://example.com.",
        "https://8.8.8.8/path",
        "https://1.1.1.1:8443/",
        "https://[2606:4700:4700::1111]/path",
        "https://[::ffff:8.8.8.8]/path",
        "https://xn--bcher-kva.example/path",
        "https://b\u00fccher.example/path",
    ],
)
def test_public_destinations_are_accepted(url):
    validate_public_destination_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://LOCALHOST/",
        "http://localhost:8000/path",
        "http://sub.localhost/",
        "http://printer.local/",
        "http://service.internal/",
        "http://router.home.arpa/",
        "http://host.lan/",
        "http://intranet/",
        "http://myserver/path",
        "http://localhost./",
        "http://LOCALHOST./path",
    ],
)
def test_local_and_single_label_hostnames_are_rejected(url):
    with pytest.raises(ValidationError):
        validate_public_destination_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://sub.localhost/",
        "http://printer.local/",
        "http://service.internal/",
        "http://router.home.arpa/",
    ],
)
def test_local_hosts_use_public_host_message(url):
    with pytest.raises(ValidationError) as error:
        validate_public_destination_url(url)

    assert error.value.code == "non_public_host"
    assert PUBLIC_HOST_MESSAGE in error.value.messages


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://127.0.0.1:8000/admin",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0/",
        "http://100.64.0.1/",
        "http://224.0.0.1/",
        "http://240.0.0.1/",
        "http://255.255.255.255/",
        "http://[::1]/",
        "http://[::]/",
        "http://[fc00::1]/",
        "http://[fe80::1]/",
        "http://[ff02::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://[::ffff:192.168.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[::ffff:224.0.0.1]/",
        "http://[::ffff:0.0.0.0]/",
    ],
)
def test_non_public_ip_literals_are_rejected(url):
    with pytest.raises(ValidationError) as error:
        validate_public_destination_url(url)

    assert error.value.code == "non_public_host"
    assert PUBLIC_HOST_MESSAGE in error.value.messages


def test_public_ipv4_mapped_ipv6_is_evaluated_by_its_ipv4_address():
    validate_public_destination_url("https://[::ffff:8.8.8.8]/path")


def test_public_validator_does_not_perform_dns_lookups():
    with (
        patch("socket.getaddrinfo", side_effect=AssertionError("DNS lookup attempted")),
        patch("socket.gethostbyname", side_effect=AssertionError("DNS lookup attempted")),
    ):
        validate_public_destination_url("https://does-not-resolve.invalid/path")
        with pytest.raises(ValidationError):
            validate_public_destination_url("http://127.0.0.1/")


@pytest.mark.parametrize(
    ("url", "message", "code"),
    [
        ("ftp://example.com/file", INVALID_DESTINATION_MESSAGE, "invalid"),
        ("javascript:alert(1)", INVALID_DESTINATION_MESSAGE, "invalid"),
        ("https://user:pass@example.com/", CREDENTIALS_MESSAGE, "credentials"),
        ("https://example.com/a b", UNSAFE_CHARACTERS_MESSAGE, "unsafe_characters"),
        ("https://example.com\\path", UNSAFE_CHARACTERS_MESSAGE, "unsafe_characters"),
        ("https://example.com/%zz", INVALID_DESTINATION_MESSAGE, "invalid"),
        (
            "https://example.com/" + "a" * MAX_DESTINATION_URL_LENGTH,
            TOO_LONG_MESSAGE,
            "max_length",
        ),
    ],
)
def test_public_validator_preserves_existing_validation_errors(url, message, code):
    with pytest.raises(ValidationError) as error:
        validate_public_destination_url(url)

    assert error.value.code == code
    assert message in error.value.messages


def test_public_validator_preserves_non_string_error():
    with pytest.raises(ValidationError) as error:
        validate_public_destination_url(None)

    assert error.value.code == "invalid"
    assert INVALID_DESTINATION_MESSAGE in error.value.messages


def test_existing_validator_still_allows_registered_user_destinations():
    validate_destination_url("http://127.0.0.1/")
    validate_destination_url("http://localhost/")
    validate_destination_url("http://printer.local/")


def test_public_validator_does_not_change_existing_validator_behavior():
    validate_destination_url("https://example.com/path")
    with pytest.raises(ValidationError) as error:
        validate_destination_url("ftp://example.com/path")

    assert error.value.code == "invalid"
