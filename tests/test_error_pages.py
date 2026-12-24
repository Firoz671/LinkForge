"""Tests for LinkForge's branded error pages."""

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.template.loader import render_to_string
from django.test import Client, RequestFactory, override_settings
from django.urls import include, path
from django.views.defaults import bad_request, page_not_found, permission_denied

pytestmark = pytest.mark.django_db

User = get_user_model()

INTERNAL_DETAIL = "internal-secret-detail-9f3a"
ERROR_TEMPLATES = [
    ("400.html", "That request could not be understood."),
    ("403.html", "You don't have access to this page."),
    ("403_csrf.html", "This form could not be submitted."),
    ("404.html", "We couldn't find that page."),
    ("500.html", "Something went wrong on our side."),
]


def boom_view(request):
    raise RuntimeError(INTERNAL_DETAIL)


urlpatterns = [
    path("__boom__/", boom_view),
    path("", include("config.urls")),
]


def error_request(path="/broken/"):
    request = RequestFactory().get(path)
    request.session = {}
    return request


@override_settings(DEBUG=False)
def test_bad_request_handler_renders_branded_page_without_details():
    response = bad_request(error_request(), Exception(INTERNAL_DETAIL))
    content = response.content.decode()

    assert response.status_code == 400
    assert "That request could not be understood." in content
    assert 'class="auth-page error-page"' in content
    assert "LinkForge" in content
    assert INTERNAL_DETAIL not in content
    assert "Traceback" not in content


@override_settings(DEBUG=False)
def test_permission_denied_handler_renders_branded_page_without_exception_text():
    response = permission_denied(error_request(), PermissionDenied(INTERNAL_DETAIL))
    content = response.content.decode()

    assert response.status_code == 403
    assert "You don't have access to this page." in content
    assert 'class="auth-page error-page"' in content
    assert "LinkForge" in content
    assert INTERNAL_DETAIL not in content
    assert "Traceback" not in content


@override_settings(DEBUG=False)
def test_csrf_failure_renders_branded_403_csrf_page():
    client = Client(enforce_csrf_checks=True)

    response = client.post(
        "/accounts/login/",
        {"username": "alice", "password": "Quartz-Meadow-58-Lantern"},
    )
    content = response.content.decode()

    assert response.status_code == 403
    assert "403_csrf.html" in [template.name for template in response.templates]
    assert "This form could not be submitted." in content
    assert "CSRF security check" in content
    assert "Traceback" not in content


@override_settings(DEBUG=False)
def test_unknown_url_renders_branded_404_without_echoing_request_path(client):
    response = client.get("/missing-page-4d821c/")
    content = response.content.decode()

    assert response.status_code == 404
    assert "404.html" in [template.name for template in response.templates]
    assert "We couldn't find that page." in content
    assert "Open dashboard" not in content
    assert "/missing-page-4d821c/" not in content


@override_settings(DEBUG=False)
def test_authenticated_404_offers_dashboard_instead_of_login(client):
    user = User.objects.create_user(
        username="alice",
        email="alice@example.com",
        password="Quartz-Meadow-58-Lantern",
    )
    client.force_login(user)

    response = client.get("/missing-page-4d821c/")
    content = response.content.decode()

    assert response.status_code == 404
    assert "Open dashboard" in content
    assert 'href="/dashboard/"' in content
    assert 'href="/accounts/login/"' not in content


@override_settings(DEBUG=False)
def test_page_not_found_handler_uses_exception_context_safely():
    response = page_not_found(error_request("/secret-path/"), Exception(INTERNAL_DETAIL))
    content = response.content.decode()

    assert response.status_code == 404
    assert "We couldn't find that page." in content
    assert 'class="auth-page error-page"' in content
    assert INTERNAL_DETAIL not in content
    assert "secret-path" not in content


@override_settings(
    ROOT_URLCONF=__name__,
    DEBUG=False,
    ALLOWED_HOSTS=["testserver"],
)
def test_server_error_renders_branded_500_page_without_exception_details():
    client = Client(raise_request_exception=False)

    response = client.get("/__boom__/")
    content = response.content.decode()

    assert response.status_code == 500
    assert "500.html" in [template.name for template in response.templates]
    assert "Something went wrong on our side." in content
    assert "Return home" in content
    assert "LinkForge" in content
    assert INTERNAL_DETAIL not in content
    assert "RuntimeError" not in content
    assert "Traceback" not in content


@pytest.mark.parametrize(("template_name", "heading"), ERROR_TEMPLATES)
def test_error_templates_share_branded_accessible_shell(template_name, heading):
    content = render_to_string(template_name)

    assert content.count("<h1") == 1
    assert heading in content
    assert 'id="error-title"' in content
    assert 'aria-labelledby="error-title"' in content
    assert 'id="main-content"' in content
    assert 'class="skip-link" href="#main-content"' in content
    assert 'class="site-header"' in content
    assert "Return home" in content
    assert 'href="/"' in content
    assert 'href="/accounts/login/"' in content
    assert "auth-page error-page" in content
