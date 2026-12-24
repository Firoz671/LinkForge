"""Automated tests for the LinkForge dashboard and analytics."""

import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.shortener.models import ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()

DESTINATION = "https://example.com/articles/linkforge"
PASSWORD = "Quartz-Meadow-58-Lantern"


def create_user(username="alice"):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password=PASSWORD,
    )


def login_user(client, username="alice"):
    user = create_user(username=username)
    client.force_login(user)
    return user


def create_link(
    owner,
    *,
    code="Ab12Cd9",
    destination=DESTINATION,
    click_count=0,
    created_at=None,
):
    link = ShortURL.objects.create(
        owner=owner,
        destination_url=destination,
        short_code=code,
        click_count=click_count,
    )
    if created_at is not None:
        ShortURL.objects.filter(pk=link.pk).update(created_at=created_at)
        link.refresh_from_db()
    return link


def add_clicks(link, count):
    for _ in range(count):
        link.record_click()


def metric_value(content, label):
    pattern = (
        rf'<p class="dashboard-metric__label">{re.escape(label)}</p>\s*'
        r'<p class="dashboard-metric__value">([^<]+)</p>'
    )
    match = re.search(pattern, content)
    assert match is not None, f"Missing dashboard metric {label!r}"
    return match.group(1).strip()


# Personal dashboard overview


def test_dashboard_overview_url_resolves():
    assert reverse("dashboard:overview") == "/dashboard/"


def test_dashboard_overview_requires_login(client):
    response = client.get(reverse("dashboard:overview"))

    assert response.status_code == 302
    assert response["Location"] == "/accounts/login/?next=/dashboard/"


def test_dashboard_overview_renders_with_base_template(client):
    login_user(client)

    response = client.get(reverse("dashboard:overview"))
    template_names = [template.name for template in response.templates]
    content = response.content.decode()

    assert response.status_code == 200
    assert "dashboard/overview.html" in template_names
    assert "base.html" in template_names
    assert "Your link performance." in content
    assert "Shortened URLs" in content
    assert "Total clicks" in content
    assert "Average clicks per link" in content
    assert "Recent shortened URLs" in content


def test_dashboard_overview_empty_state(client):
    login_user(client)

    response = client.get(reverse("dashboard:overview"))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["total_links"] == 0
    assert response.context["total_clicks"] == 0
    assert response.context["average_clicks"] == 0.0
    assert response.context["recent_links"] == []
    assert metric_value(content, "Shortened URLs") == "0"
    assert metric_value(content, "Total clicks") == "0"
    assert metric_value(content, "Average clicks per link") == "0.0"
    assert "No short links yet." in content
    assert f'href="{reverse("shortener:create")}"' in content
    assert "dashboard-recent-list" not in content


def test_dashboard_overview_lifetime_totals_are_scoped_to_owner(client):
    alice = login_user(client)
    clicked_link = create_link(alice, code="ALICE01")
    add_clicks(clicked_link, 2)
    second_link = create_link(alice, code="ALICE02")
    add_clicks(second_link, 5)
    create_link(alice, code="ALICE03", destination="https://example.com/zero-clicks")

    bob = create_user(username="bob")
    bob_link = create_link(
        bob,
        code="BOB0001",
        destination="https://example.com/bob-only",
        click_count=100,
    )

    response = client.get(reverse("dashboard:overview"))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["total_links"] == 3
    assert response.context["total_clicks"] == 7
    assert response.context["average_clicks"] == pytest.approx(7 / 3)
    assert metric_value(content, "Shortened URLs") == "3"
    assert metric_value(content, "Total clicks") == "7"
    assert metric_value(content, "Average clicks per link") == "2.3"
    assert "https://example.com/bob-only" not in content
    assert f"/{bob_link.short_code}" not in content


def test_dashboard_overview_average_includes_zero_click_links(client):
    alice = login_user(client)
    create_link(alice, code="AAAAAAA")
    create_link(alice, code="BBBBBBB")
    create_link(alice, code="CCCCCCC")

    response = client.get(reverse("dashboard:overview"))

    assert response.context["total_links"] == 3
    assert response.context["total_clicks"] == 0
    assert response.context["average_clicks"] == 0.0


def test_dashboard_overview_recent_links_are_newest_five_for_owner(client):
    alice = login_user(client)
    now = timezone.now()
    created_links = []
    for index in range(6):
        link = create_link(
            alice,
            code=f"CODE00{index + 1}",
            destination=f"https://example.com/link-{index + 1}",
            click_count=index + 1,
            created_at=now - timedelta(days=index),
        )
        created_links.append(link)

    bob = create_user(username="bob")
    create_link(
        bob,
        code="BOBLINK",
        destination="https://example.com/bob-newest",
        created_at=now + timedelta(minutes=5),
    )

    response = client.get(reverse("dashboard:overview"))
    content = response.content.decode()
    recent_codes = [link.short_code for link in response.context["recent_links"]]

    assert response.status_code == 200
    assert recent_codes == ["CODE001", "CODE002", "CODE003", "CODE004", "CODE005"]
    assert [link.pk for link in response.context["recent_links"]] == [
        link.pk for link in created_links[:5]
    ]
    for code in recent_codes:
        assert f"/{code}" in content
    assert "https://example.com/link-6" not in content
    assert "https://example.com/bob-newest" not in content


def test_dashboard_overview_recent_links_show_click_counts(client):
    alice = login_user(client)
    link = create_link(alice, code="Ab12Cd9")
    add_clicks(link, 3)
    link.refresh_from_db()

    response = client.get(reverse("dashboard:overview"))
    content = response.content.decode()

    assert response.context["total_clicks"] == 3
    assert response.context["recent_links"] == [link]
    assert re.search(
        rf'<span class="dashboard-recent-item__code">/{link.short_code}</span>.*?'
        r"<dt>Clicks</dt>\s*<dd>3</dd>",
        content,
        re.DOTALL,
    )


def test_dashboard_overview_escapes_user_controlled_destination(client):
    alice = login_user(client)
    create_link(
        alice,
        code="XSS1234",
        destination="https://example.com/?q=<script>alert(1)</script>",
    )

    response = client.get(reverse("dashboard:overview"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content


def test_dashboard_overview_uses_constant_number_of_queries(client, django_assert_num_queries):
    alice = login_user(client)
    for index in range(8):
        create_link(alice, code=f"QUERY0{index}")

    with django_assert_num_queries(4):
        response = client.get(reverse("dashboard:overview"))

    assert response.status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_dashboard_overview_rejects_unsafe_methods(client, method):
    login_user(client)

    response = getattr(client, method)(reverse("dashboard:overview"))

    assert response.status_code == 405
