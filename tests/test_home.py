from pathlib import Path

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_home_url_resolves_to_root():
    assert reverse("home") == "/"


def test_landing_page_renders_with_base_template(client):
    response = client.get(reverse("home"))
    template_names = [template.name for template in response.templates]

    assert response.status_code == 200
    assert "home.html" in template_names
    assert "base.html" in template_names


def test_landing_page_renders_guest_first_shortener_form(client):
    response = client.get(reverse("home"))
    content = response.content.decode()

    assert "LinkForge" in content
    assert "Short links." in content
    assert "How it works" in content
    assert "No account needed to start" in content
    assert "Link shortening is live" in content
    assert "Link shortening, click counts, and the analytics dashboard are live." in content
    assert "Dashboard &amp; click analytics" in content
    assert "coming soon" not in content
    assert "on the roadmap" not in content
    assert "Link shortening is not live just yet." not in content
    assert 'action="/"' in content
    assert 'name="destination_url"' in content
    assert "Create a free account" in content
    assert 'href="/links/"' in content
    assert 'href="/links/new/"' not in content
    assert 'href="/dashboard/"' not in content
    assert "bootstrap@5.3.9" in content


def test_authenticated_landing_page_promotes_shortener_tools(client, django_user_model):
    user = django_user_model.objects.create_user(
        username="alice",
        email="alice@example.com",
    )
    client.force_login(user)

    response = client.get(reverse("home"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "Shorten a URL" in content
    assert "View your links" in content
    assert "Your link library is ready." in content
    assert "Ready to forge your next link?" in content
    assert 'action="/"' in content
    assert content.count('href="/links/new/"') >= 2
    assert content.count('href="/links/"') >= 3
    assert content.count('href="/dashboard/"') >= 3
    assert "Open dashboard" in content
    assert "follow click trends in" in content
    assert "Link shortening, click counts, and the analytics dashboard are live." in content
    assert "Detailed analytics are on the roadmap." not in content
    assert "coming in a future phase" not in content


def test_main_js_includes_copy_to_clipboard_support():
    script_path = finders.find("js/main.js")
    source = Path(script_path).read_text(encoding="utf-8")

    assert "navigator.clipboard" in source
    assert 'querySelectorAll("[data-copy-text]")' in source


@pytest.mark.parametrize("asset", ["css/style.css", "js/main.js", "images/logo-mark.svg"])
def test_static_assets_are_discoverable(asset):
    assert finders.find(asset) is not None
