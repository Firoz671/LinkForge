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


def test_landing_page_contains_brand_and_placeholder_cta(client):
    response = client.get(reverse("home"))
    content = response.content.decode()

    assert "LinkForge" in content
    assert "Short links." in content
    assert "How it works" in content
    assert "Link shortening is not live just yet." in content
    assert "bootstrap@5.3.9" in content


@pytest.mark.parametrize("asset", ["css/style.css", "js/main.js", "images/logo-mark.svg"])
def test_static_assets_are_discoverable(asset):
    assert finders.find(asset) is not None
