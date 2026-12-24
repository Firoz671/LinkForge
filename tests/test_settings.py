from django.apps import apps
from django.conf import settings


def test_core_project_settings():
    assert settings.TIME_ZONE == "Asia/Dhaka"
    assert settings.LANGUAGE_CODE == "en-us"
    assert settings.USE_TZ is True
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    assert settings.STATIC_URL == "/static/"
    assert settings.BASE_DIR / "static" in settings.STATICFILES_DIRS
    assert settings.BASE_DIR / "templates" in settings.TEMPLATES[0]["DIRS"]


def test_reserved_apps_are_registered():
    assert apps.is_installed("apps.accounts")
    assert apps.is_installed("apps.shortener")
    assert apps.is_installed("apps.dashboard")


def test_auth_redirects_are_configured():
    assert settings.LOGIN_URL == "/accounts/login/"
    assert settings.LOGIN_REDIRECT_URL == "/dashboard/"
    assert settings.LOGOUT_REDIRECT_URL == "/"
