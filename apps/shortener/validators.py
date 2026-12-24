"""Validation helpers for LinkForge destination URLs."""

import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

MAX_DESTINATION_URL_LENGTH = 2048
ALLOWED_DESTINATION_SCHEMES = ("http", "https")

INVALID_DESTINATION_MESSAGE = "Enter a valid http:// or https:// URL."
CREDENTIALS_MESSAGE = "Destination URLs must not include a username or password."
UNSAFE_CHARACTERS_MESSAGE = (
    "Destination URLs must not contain control characters, whitespace, or backslashes."
)
TOO_LONG_MESSAGE = f"Destination URLs must be {MAX_DESTINATION_URL_LENGTH} characters or fewer."
PUBLIC_HOST_MESSAGE = "Destination URLs must use a public hostname or IP address."
LOCAL_HOST_SUFFIXES = (
    "localhost",
    "local",
    "internal",
    "home.arpa",
    "lan",
    "localdomain",
    "intranet",
)

_url_validator = URLValidator(
    schemes=list(ALLOWED_DESTINATION_SCHEMES),
    message=INVALID_DESTINATION_MESSAGE,
)
_malformed_percent_pattern = re.compile(r"%(?![0-9A-Fa-f]{2})")


def validate_destination_url(value):
    """Validate an explicit, safe http(s) destination URL without fetching it."""
    if not isinstance(value, str):
        raise ValidationError(INVALID_DESTINATION_MESSAGE, code="invalid")

    if len(value) > MAX_DESTINATION_URL_LENGTH:
        raise ValidationError(TOO_LONG_MESSAGE, code="max_length")

    if "\\" in value or any(
        character.isspace() or unicodedata.category(character) == "Cc" for character in value
    ):
        raise ValidationError(UNSAFE_CHARACTERS_MESSAGE, code="unsafe_characters")

    if _malformed_percent_pattern.search(value):
        raise ValidationError(INVALID_DESTINATION_MESSAGE, code="invalid")

    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValidationError(INVALID_DESTINATION_MESSAGE, code="invalid") from exc

    if parsed.username is not None or parsed.password is not None:
        raise ValidationError(CREDENTIALS_MESSAGE, code="credentials")

    if parsed.scheme.lower() not in ALLOWED_DESTINATION_SCHEMES or not hostname:
        raise ValidationError(INVALID_DESTINATION_MESSAGE, code="invalid")

    _url_validator(value)


def _normalize_hostname(hostname):
    """Return a lower-case ASCII hostname without a trailing dot."""
    if not isinstance(hostname, str) or not hostname:
        raise ValidationError(PUBLIC_HOST_MESSAGE, code="non_public_host")
    try:
        return hostname.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError as exc:
        raise ValidationError(INVALID_DESTINATION_MESSAGE, code="invalid") from exc


def _is_non_public_ip(ip):
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_public_destination_url(value):
    """Validate a destination URL whose hostname must be publicly routable.

    Existing LinkForge validation runs unchanged first. This stricter check is
    intended for guest-created links and never performs DNS lookups or fetches
    the destination. Private DNS names that resolve to internal addresses are
    therefore not detected here.
    """
    validate_destination_url(value)
    parsed = urlsplit(value)
    hostname = _normalize_hostname(parsed.hostname)
    if not hostname:
        raise ValidationError(PUBLIC_HOST_MESSAGE, code="non_public_host")

    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None

    if ip is not None:
        if _is_non_public_ip(ip):
            raise ValidationError(PUBLIC_HOST_MESSAGE, code="non_public_host")
        return

    if "." not in hostname:
        raise ValidationError(PUBLIC_HOST_MESSAGE, code="non_public_host")
    for suffix in LOCAL_HOST_SUFFIXES:
        if hostname == suffix or hostname.endswith(f".{suffix}"):
            raise ValidationError(PUBLIC_HOST_MESSAGE, code="non_public_host")
