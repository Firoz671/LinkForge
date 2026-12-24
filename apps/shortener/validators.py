"""Validation helpers for LinkForge destination URLs."""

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
