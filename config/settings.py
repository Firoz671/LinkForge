"""Django settings for the LinkForge project."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable safely."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_positive_int(name: str, default: int) -> int:
    """Parse a positive integer environment variable safely."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be a positive integer.") from exc
    if parsed <= 0:
        raise ImproperlyConfigured(f"{name} must be a positive integer.")
    return parsed


def _env_non_negative_int(name: str, default: int) -> int:
    """Parse a non-negative integer environment variable safely."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be a non-negative integer.") from exc
    if parsed < 0:
        raise ImproperlyConfigured(f"{name} must be a non-negative integer.")
    return parsed


SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "SECRET_KEY is missing. Add it to your .env file or environment variables."
    )

DEBUG = _env_bool("DEBUG", default=False)

ALLOWED_HOSTS = [host.strip() for host in os.getenv("ALLOWED_HOSTS", "").split(",") if host.strip()]


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts.apps.AccountsConfig",
    "apps.shortener.apps.ShortenerConfig",
    "apps.dashboard.apps.DashboardConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.accounts.context_processors.pending_guest_claim",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"


# Database

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Asia/Dhaka"

USE_I18N = True

USE_TZ = True


# Static files

STATIC_URL = "/static/"

STATICFILES_DIRS = [BASE_DIR / "static"]

STATIC_ROOT = BASE_DIR / "staticfiles"


# Default primary key field type

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Authentication redirects
# Successful login and registration land on the personal dashboard, while
# logging out always returns visitors to the public landing page.

LOGIN_URL = "/accounts/login/"

LOGIN_REDIRECT_URL = "/dashboard/"

LOGOUT_REDIRECT_URL = "/"


# Guest mode
# Guest ownership lives in the server-side session and expires after this
# sliding window. Management access ends at expiry; live short links remain.

GUEST_SESSION_TTL_DAYS = _env_positive_int("GUEST_SESSION_TTL_DAYS", 30)

# Abuse prevention limits. Fixed windows are aligned to their window length
# and only guest/anonymous actions consult these values.

GUEST_CREATE_SESSION_LIMIT = _env_positive_int("GUEST_CREATE_SESSION_LIMIT", 5)

GUEST_CREATE_SESSION_WINDOW_SECONDS = 10 * 60

GUEST_CREATE_IP_HOURLY_LIMIT = _env_positive_int("GUEST_CREATE_IP_HOURLY_LIMIT", 20)

GUEST_CREATE_IP_DAILY_LIMIT = _env_positive_int("GUEST_CREATE_IP_DAILY_LIMIT", 50)

GUEST_MAX_ACTIVE_LINKS = _env_positive_int("GUEST_MAX_ACTIVE_LINKS", 25)

GUEST_MUTATION_HOURLY_LIMIT = _env_positive_int("GUEST_MUTATION_HOURLY_LIMIT", 30)

GUEST_CLAIM_HOURLY_LIMIT = _env_positive_int("GUEST_CLAIM_HOURLY_LIMIT", 10)

HOURLY_WINDOW_SECONDS = 60 * 60

DAILY_WINDOW_SECONDS = 24 * 60 * 60


# Trusted proxy configuration
# Forwarded headers are ignored unless TRUSTED_PROXY_COUNT is explicitly set
# to the number of reverse proxies in front of Django.

TRUSTED_PROXY_COUNT = _env_non_negative_int("TRUSTED_PROXY_COUNT", 0)


# Cookie security
# Defaults keep local HTTP development working. Production deployments should
# set both environment variables to True when served over HTTPS.

SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", default=False)

CSRF_COOKIE_SECURE = _env_bool("CSRF_COOKIE_SECURE", default=False)


# Email

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.console.EmailBackend",
    },
}
