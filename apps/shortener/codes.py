"""Short-code generation helpers for LinkForge."""

import string

from django.utils.crypto import get_random_string

SHORT_CODE_LENGTH = 7
SHORT_CODE_ALPHABET = string.ascii_letters + string.digits
SHORT_CODE_PATTERN = rf"[A-Za-z0-9]{{{SHORT_CODE_LENGTH}}}"
MAX_CODE_GENERATION_ATTEMPTS = 10


class ShortCodeGenerationError(Exception):
    """Raised when a unique short code cannot be generated."""


def generate_short_code():
    """Return a random, case-sensitive Base62 short code."""
    return get_random_string(SHORT_CODE_LENGTH, allowed_chars=SHORT_CODE_ALPHABET)
