"""Shared pytest configuration for LinkForge tests."""

import pytest

FAST_PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def use_fast_password_hasher(settings):
    """Speed up auth tests; the dedicated hashing test restores the real hasher."""
    settings.PASSWORD_HASHERS = FAST_PASSWORD_HASHERS
