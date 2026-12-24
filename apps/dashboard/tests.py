"""Automated tests for the LinkForge dashboard and analytics."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.urls import reverse
from django.utils import timezone

from apps.dashboard.analytics import (
    DateRange,
    get_click_trend,
    get_distribution_summary,
    get_trend_summary,
    resolve_date_range,
)
from apps.shortener.models import Click, ShortURL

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


def add_click_at(link, clicked_at):
    """Record a click through the model and move it to a deterministic timestamp."""
    link.record_click()
    click = link.clicks.order_by("-pk").first()
    Click.objects.filter(pk=click.pk).update(clicked_at=clicked_at)
    click.refresh_from_db()
    return click


def local_dt(year, month, day, hour=0, minute=0):
    return datetime(
        year,
        month,
        day,
        hour,
        minute,
        tzinfo=timezone.get_current_timezone(),
    )


def freeze_today(monkeypatch, today=date(2026, 12, 24)):
    monkeypatch.setattr(timezone, "localdate", lambda: today)


def analytics_url(params=None):
    url = reverse("dashboard:analytics")
    if not params:
        return url
    query = "&".join(f"{key}={value}" for key, value in params.items())
    return f"{url}?{query}"


def link_analytics_url(link, params=None):
    url = reverse("dashboard:link-detail", args=[link.pk])
    if not params:
        return url
    query = "&".join(f"{key}={value}" for key, value in params.items())
    return f"{url}?{query}"


def metric_value(content, label):
    pattern = (
        rf'<p class="dashboard-metric__label">{re.escape(label)}</p>\s*'
        r'<p class="dashboard-metric__value[^"]*">([^<]+)</p>'
    )
    match = re.search(pattern, content)
    assert match is not None, f"Missing dashboard metric {label!r}"
    return match.group(1).strip()


def extract_json_script(content, element_id):
    pattern = (
        rf'<script id="{re.escape(element_id)}" type="application/json">'
        r"(.*?)</script>"
    )
    match = re.search(pattern, content, re.DOTALL)
    assert match is not None, f"Missing JSON script {element_id!r}"
    return json.loads(match.group(1))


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


# Date-range resolution


def test_date_range_boundaries_are_local_midnight_in_active_timezone():
    date_range = DateRange(start_date=date(2026, 12, 20), end_date=date(2026, 12, 24))
    tz = timezone.get_current_timezone()

    assert date_range.start_dt == datetime(2026, 12, 20, 0, 0, tzinfo=tz)
    assert date_range.end_dt == datetime(2026, 12, 25, 0, 0, tzinfo=tz)
    assert date_range.start_dt.utcoffset() == timedelta(hours=6)
    assert date_range.span_days == 5


def test_resolve_date_range_defaults_to_last_30_days():
    calls = []

    def earliest_click_provider():
        calls.append(True)
        return None

    date_range = resolve_date_range(
        {},
        earliest_click_provider=earliest_click_provider,
        today=date(2026, 12, 24),
    )

    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.selected == "30d"
    assert date_range.granularity == "day"
    assert date_range.is_custom is False
    assert date_range.notice == ""
    assert calls == []


def test_resolve_date_range_valid_custom_range_takes_precedence():
    def earliest_click_provider():
        return None

    date_range = resolve_date_range(
        {"range": "7d", "start": "2026-12-01", "end": "2026-12-03"},
        earliest_click_provider=earliest_click_provider,
        today=date(2026, 12, 24),
    )

    assert date_range.start_date == date(2026, 12, 1)
    assert date_range.end_date == date(2026, 12, 3)
    assert date_range.selected == "custom"
    assert date_range.granularity == "day"
    assert date_range.is_custom is True
    assert date_range.notice == ""


@pytest.mark.parametrize(
    ("params", "notice_fragment"),
    [
        ({"range": "bogus"}, "Unknown date range"),
        ({"start": "2026-12-01"}, "Enter both a start date and an end date"),
        ({"end": "2026-12-01"}, "Enter both a start date and an end date"),
        ({"range": "7d", "start": "2026-12-01"}, "Enter both a start date and an end date"),
        ({"start": "not-a-date", "end": "2026-12-10"}, "YYYY-MM-DD"),
        ({"start": "2026-02-30", "end": "2026-03-01"}, "YYYY-MM-DD"),
        ({"start": "20261201", "end": "20261210"}, "YYYY-MM-DD"),
        ({"start": "2026-12-10", "end": "2026-12-01"}, "on or before"),
        ({"start": "2026-12-01", "end": "2026-12-25"}, "cannot be in the future"),
        ({"start": "2025-12-23", "end": "2026-12-24"}, "at most 366 days"),
    ],
)
def test_resolve_date_range_invalid_or_excessive_falls_back_to_30_days(params, notice_fragment):
    def earliest_click_provider():
        return None

    date_range = resolve_date_range(
        params,
        earliest_click_provider=earliest_click_provider,
        today=date(2026, 12, 24),
    )

    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.selected == "30d"
    assert date_range.is_custom is False
    assert notice_fragment in date_range.notice
    assert "last 30 days" in date_range.notice


def test_resolve_date_range_allows_custom_range_of_exactly_366_days():
    def earliest_click_provider():
        return None

    date_range = resolve_date_range(
        {"start": "2025-12-24", "end": "2026-12-24"},
        earliest_click_provider=earliest_click_provider,
        today=date(2026, 12, 24),
    )

    assert date_range.selected == "custom"
    assert date_range.span_days == 366
    assert date_range.notice == ""


def test_resolve_date_range_all_time_without_clicks_uses_today():
    def earliest_click_provider():
        return None

    date_range = resolve_date_range(
        {"range": "all"},
        earliest_click_provider=earliest_click_provider,
        today=date(2026, 12, 24),
    )

    assert date_range.start_date == date(2026, 12, 24)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.selected == "all"
    assert date_range.granularity == "day"
    assert date_range.notice == ""


def test_resolve_date_range_all_time_uses_local_date_and_daily_for_short_span():
    calls = []

    def earliest_click_provider():
        calls.append(True)
        return datetime(2026, 12, 19, 18, 30, tzinfo=UTC)

    date_range = resolve_date_range(
        {"range": "all"},
        earliest_click_provider=earliest_click_provider,
        today=date(2026, 12, 24),
    )

    assert calls == [True]
    assert date_range.start_date == date(2026, 12, 20)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.selected == "all"
    assert date_range.granularity == "day"
    assert date_range.span_days == 5


def test_resolve_date_range_all_time_switches_to_monthly_after_90_days():
    today = date(2026, 12, 24)

    def daily_provider():
        return local_dt(2026, 9, 26, 10)

    def monthly_provider():
        return local_dt(2026, 9, 25, 10)

    daily = resolve_date_range(
        {"range": "all"},
        earliest_click_provider=daily_provider,
        today=today,
    )
    monthly = resolve_date_range(
        {"range": "all"},
        earliest_click_provider=monthly_provider,
        today=today,
    )

    assert daily.span_days == 90
    assert daily.granularity == "day"
    assert monthly.span_days == 91
    assert monthly.granularity == "month"


def test_get_click_trend_monthly_zero_fills_across_year_boundary():
    alice = create_user()
    link = create_link(alice, code="YEAR001")
    add_click_at(link, local_dt(2025, 11, 15, 12))
    add_click_at(link, local_dt(2026, 1, 5, 12))
    date_range = DateRange(
        start_date=date(2025, 11, 15),
        end_date=date(2026, 1, 10),
        granularity="month",
        selected="custom",
        is_custom=True,
    )

    series = get_click_trend(Click.objects.filter(short_url__owner=alice), date_range)

    assert [point["date"] for point in series] == [
        "2025-11-01",
        "2025-12-01",
        "2026-01-01",
    ]
    assert [point["label"] for point in series] == ["Nov 2025", "Dec 2025", "Jan 2026"]
    assert [point["full_label"] for point in series] == [
        "November 2025",
        "December 2025",
        "January 2026",
    ]
    assert [point["count"] for point in series] == [1, 0, 1]


# Analytics overview with date-range filtering


def test_analytics_overview_url_resolves():
    assert reverse("dashboard:analytics") == "/dashboard/analytics/"


def test_analytics_overview_requires_login(client):
    response = client.get(reverse("dashboard:analytics"))

    assert response.status_code == 302
    assert response["Location"] == "/accounts/login/?next=/dashboard/analytics/"


def test_analytics_overview_renders_with_base_template(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(reverse("dashboard:analytics"))
    template_names = [template.name for template in response.templates]
    content = response.content.decode()

    assert response.status_code == 200
    assert "dashboard/analytics.html" in template_names
    assert "base.html" in template_names
    assert "Click analytics." in content
    assert "Filter your analytics" in content
    assert "Clicks in range" in content
    assert "Links with clicks" in content
    assert "Top link" in content


def test_analytics_overview_empty_state_without_links(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(reverse("dashboard:analytics"))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 0
    assert response.context["total_links"] == 0
    assert response.context["active_links_count"] == 0
    assert response.context["top_links"] == []
    assert response.context["distribution"] == []
    assert metric_value(content, "Clicks in range") == "0"
    assert metric_value(content, "Links with clicks") == "0"
    assert metric_value(content, "Top link") == "&mdash;"
    assert "No short links yet." in content
    assert "No clicks in this range." not in content
    assert "dashboard-data-block" not in content
    assert "View click trend data table" not in content


def test_analytics_overview_empty_state_with_links_but_no_clicks_in_range(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="NOCLICK")
    add_click_at(link, local_dt(2025, 1, 5, 12))

    response = client.get(analytics_url({"range": "30d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["total_links"] == 1
    assert response.context["period_total_clicks"] == 0
    assert "No clicks in this range." in content
    assert f'href="{reverse("dashboard:analytics")}?range=all"' in content
    assert "No short links yet." not in content


def test_analytics_overview_all_time_empty_state_with_links(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    create_link(alice, code="NOCLICK")

    response = client.get(analytics_url({"range": "all"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 0
    assert "No clicks recorded yet." in content
    assert "No clicks in this range." not in content


def test_analytics_overview_default_range_is_30_days(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(reverse("dashboard:analytics"))
    content = response.content.decode()
    date_range = response.context["date_range"]
    series = response.context["trend_series"]

    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.selected == "30d"
    assert date_range.notice == ""
    assert len(series) == 30
    assert series[0]["date"] == "2026-11-25"
    assert series[0]["label"] == "Nov 25"
    assert series[-1]["date"] == "2026-12-24"
    assert series[-1]["label"] == "Dec 24"
    assert all(point["count"] == 0 for point in series)
    active = re.search(r'<a\b[^>]*href="/dashboard/analytics/\?range=30d"[^>]*>', content)
    assert active is not None
    assert "is-active" in active.group(0)
    assert 'aria-current="true"' in active.group(0)
    assert content.count("dashboard-preset is-active") == 1


@pytest.mark.parametrize(("range_name", "days"), [("7d", 7), ("30d", 30), ("90d", 90)])
def test_analytics_overview_preset_ranges_are_inclusive(client, monkeypatch, range_name, days):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(analytics_url({"range": range_name}))
    date_range = response.context["date_range"]
    series = response.context["trend_series"]

    assert response.status_code == 200
    assert date_range.selected == range_name
    assert date_range.start_date == date(2026, 12, 24) - timedelta(days=days - 1)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.granularity == "day"
    assert len(series) == days


def test_analytics_overview_valid_custom_range(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(analytics_url({"start": "2026-12-01", "end": "2026-12-10"}))
    content = response.content.decode()
    date_range = response.context["date_range"]
    series = response.context["trend_series"]

    assert response.status_code == 200
    assert date_range.start_date == date(2026, 12, 1)
    assert date_range.end_date == date(2026, 12, 10)
    assert date_range.selected == "custom"
    assert date_range.is_custom is True
    assert date_range.notice == ""
    assert len(series) == 10
    assert response.context["custom_start"] == "2026-12-01"
    assert response.context["custom_end"] == "2026-12-10"
    assert 'name="start"' in content
    assert 'value="2026-12-01"' in content
    assert 'value="2026-12-10"' in content
    assert "dashboard-preset is-active" not in content


def test_analytics_overview_valid_single_day_custom_range(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(analytics_url({"start": "2026-12-10", "end": "2026-12-10"}))

    assert response.status_code == 200
    assert response.context["date_range"].span_days == 1
    assert len(response.context["trend_series"]) == 1
    assert response.context["trend_series"][0]["date"] == "2026-12-10"


@pytest.mark.parametrize(
    ("params", "notice_fragment"),
    [
        ({"range": "bogus"}, "Unknown date range"),
        ({"start": "2026-12-01"}, "Enter both a start date and an end date"),
        ({"end": "2026-12-01"}, "Enter both a start date and an end date"),
        ({"start": "not-a-date", "end": "2026-12-10"}, "YYYY-MM-DD"),
        ({"start": "2026-02-30", "end": "2026-03-01"}, "YYYY-MM-DD"),
        ({"start": "20261201", "end": "20261210"}, "YYYY-MM-DD"),
        ({"start": "2026-12-10", "end": "2026-12-01"}, "on or before"),
        ({"start": "2026-12-01", "end": "2026-12-25"}, "cannot be in the future"),
        ({"start": "2025-12-23", "end": "2026-12-24"}, "at most 366 days"),
    ],
)
def test_analytics_overview_invalid_filters_fall_back_with_inline_notice(
    client, monkeypatch, params, notice_fragment
):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(analytics_url(params))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "30d"
    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.is_custom is False
    assert notice_fragment in date_range.notice
    assert 'role="alert"' in content
    assert notice_fragment in content
    assert response.context["custom_start"] == ""
    assert response.context["custom_end"] == ""
    assert len(response.context["trend_series"]) == 30


def test_analytics_overview_invalid_filter_input_is_not_echoed(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(
        reverse("dashboard:analytics") + "?start=%3Cscript%3Ealert(1)%3C/script%3E&end=2026-12-10"
    )
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "alert(1)" not in content
    assert response.context["date_range"].selected == "30d"
    assert "YYYY-MM-DD" in content


def test_analytics_overview_custom_range_of_366_days_is_allowed(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)
    start = date(2026, 12, 24) - timedelta(days=365)

    response = client.get(analytics_url({"start": start.isoformat(), "end": "2026-12-24"}))

    assert response.status_code == 200
    assert response.context["date_range"].selected == "custom"
    assert response.context["date_range"].span_days == 366
    assert len(response.context["trend_series"]) == 366
    assert response.context["date_range"].notice == ""


def test_analytics_overview_respects_local_day_boundaries_and_timezone(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="TZBOUND")
    add_click_at(link, datetime(2026, 12, 19, 17, 59, 59, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 19, 18, 0, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 20, 17, 59, 59, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 20, 18, 0, tzinfo=UTC))

    response = client.get(analytics_url({"start": "2026-12-20", "end": "2026-12-20"}))
    series = response.context["trend_series"]

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 2
    assert len(series) == 1
    assert series[0]["date"] == "2026-12-20"
    assert series[0]["label"] == "Dec 20"
    assert series[0]["full_label"] == "Dec 20, 2026"
    assert series[0]["count"] == 2
    assert response.context["top_links"][0]["clicks"] == 2
    assert response.context["top_links"][0]["lifetime_clicks"] == 4


def test_analytics_overview_groups_clicks_by_local_date(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="TZGROUP")
    add_click_at(link, datetime(2026, 12, 19, 18, 30, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 20, 18, 30, tzinfo=UTC))

    response = client.get(analytics_url({"start": "2026-12-20", "end": "2026-12-21"}))
    series = response.context["trend_series"]

    assert [point["date"] for point in series] == ["2026-12-20", "2026-12-21"]
    assert [point["label"] for point in series] == ["Dec 20", "Dec 21"]
    assert [point["count"] for point in series] == [1, 1]


def test_analytics_overview_trend_is_zero_filled_and_rendered(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="ZEROFIL")
    add_click_at(link, local_dt(2026, 12, 19, 10))
    add_click_at(link, local_dt(2026, 12, 19, 11))
    add_click_at(link, local_dt(2026, 12, 24, 10))

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()
    series = response.context["trend_series"]

    assert [point["date"] for point in series] == [
        "2026-12-18",
        "2026-12-19",
        "2026-12-20",
        "2026-12-21",
        "2026-12-22",
        "2026-12-23",
        "2026-12-24",
    ]
    assert [point["count"] for point in series] == [0, 2, 0, 0, 0, 0, 1]
    assert response.context["period_total_clicks"] == 3
    assert "View click trend data table" in content
    assert re.search(
        r'<th scope="row">Dec 19, 2026</th>\s*<td class="text-end">2</td>',
        content,
    )
    assert re.search(
        r'<th scope="row">Dec 20, 2026</th>\s*<td class="text-end">0</td>',
        content,
    )


def test_analytics_overview_all_time_short_span_uses_daily_buckets(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="ALLDAYS")
    add_click_at(link, local_dt(2026, 12, 20, 10))
    bob = create_user(username="bob")
    bob_link = create_link(bob, code="BOBOLD1")
    add_click_at(bob_link, local_dt(2026, 1, 5, 10))

    response = client.get(analytics_url({"range": "all"}))
    date_range = response.context["date_range"]
    series = response.context["trend_series"]

    assert response.status_code == 200
    assert date_range.selected == "all"
    assert date_range.start_date == date(2026, 12, 20)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.granularity == "day"
    assert [point["date"] for point in series] == [
        "2026-12-20",
        "2026-12-21",
        "2026-12-22",
        "2026-12-23",
        "2026-12-24",
    ]
    assert [point["count"] for point in series] == [1, 0, 0, 0, 0]


def test_analytics_overview_all_time_long_span_uses_monthly_buckets(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="ALLMONTH")
    add_click_at(link, local_dt(2026, 9, 25, 10))
    add_click_at(link, local_dt(2026, 12, 24, 9))

    response = client.get(analytics_url({"range": "all"}))
    content = response.content.decode()
    date_range = response.context["date_range"]
    series = response.context["trend_series"]

    assert response.status_code == 200
    assert date_range.start_date == date(2026, 9, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert date_range.granularity == "month"
    assert date_range.span_days == 91
    assert [point["date"] for point in series] == [
        "2026-09-01",
        "2026-10-01",
        "2026-11-01",
        "2026-12-01",
    ]
    assert [point["label"] for point in series] == [
        "Sep 2026",
        "Oct 2026",
        "Nov 2026",
        "Dec 2026",
    ]
    assert [point["count"] for point in series] == [1, 0, 0, 1]
    assert "Monthly totals" in content
    assert "September 2026" in content


def test_analytics_overview_scopes_all_metrics_to_owner(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    alice_link = create_link(alice, code="ALICE01")
    add_click_at(alice_link, local_dt(2026, 12, 23, 10))
    add_click_at(alice_link, local_dt(2026, 12, 23, 11))
    bob = create_user(username="bob")
    bob_link = create_link(
        bob,
        code="BOB0001",
        destination="https://example.com/bob-secret",
    )
    for hour in range(5):
        add_click_at(bob_link, local_dt(2026, 12, 23, 12 + hour))

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 2
    assert response.context["total_links"] == 1
    assert response.context["active_links_count"] == 1
    assert sum(point["count"] for point in response.context["trend_series"]) == 2
    assert [link["short_code"] for link in response.context["top_links"]] == ["ALICE01"]
    assert [item["label"] for item in response.context["distribution"]] == ["/ALICE01"]
    assert "https://example.com/bob-secret" not in content
    assert "/BOB0001" not in content


def test_analytics_overview_top_links_and_distribution_bucket_other(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    created_at = local_dt(2026, 12, 1, 9)
    counts = [7, 6, 5, 4, 3, 2, 1, 0]
    for index, count in enumerate(counts, start=1):
        link = create_link(
            alice,
            code=f"TOP000{index}",
            destination=f"https://example.com/top-{index}",
            created_at=created_at,
        )
        for _ in range(count):
            add_click_at(link, local_dt(2026, 12, 23, 12))

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()
    top_links = response.context["top_links"]
    distribution = response.context["distribution"]

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 28
    assert response.context["active_links_count"] == 7
    assert [link["short_code"] for link in top_links] == [
        "TOP0001",
        "TOP0002",
        "TOP0003",
        "TOP0004",
        "TOP0005",
    ]
    assert [link["clicks"] for link in top_links] == [7, 6, 5, 4, 3]
    assert [link["lifetime_clicks"] for link in top_links] == [7, 6, 5, 4, 3]
    assert [link["share_percent"] for link in top_links] == [25.0, 21.4, 17.9, 14.3, 10.7]
    assert [item["label"] for item in distribution] == [
        "/TOP0001",
        "/TOP0002",
        "/TOP0003",
        "/TOP0004",
        "/TOP0005",
        "Other links",
    ]
    assert distribution[-1] == {
        "label": "Other links",
        "short_code": None,
        "clicks": 3,
        "share_percent": 10.7,
        "is_other": True,
    }
    assert sum(item["clicks"] for item in distribution) == 28
    assert "Other links" in content
    assert "https://example.com/top-6" not in content
    assert "https://example.com/top-7" not in content
    assert "https://example.com/top-8" not in content
    assert "https://example.com/top-1" in content
    assert f'href="{reverse("dashboard:analytics")}?range=7d"' in content
    assert "/TOP0006" not in content


def test_analytics_overview_exactly_five_clicked_links_has_no_other_bucket(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    for index in range(1, 6):
        link = create_link(alice, code=f"FIVE00{index}")
        add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(analytics_url({"range": "7d"}))
    distribution = response.context["distribution"]

    assert len(response.context["top_links"]) == 5
    assert len(distribution) == 5
    assert all(item["is_other"] is False for item in distribution)
    assert all(item["clicks"] == 1 for item in distribution)
    assert sum(item["share_percent"] for item in distribution) == 100.0


def test_analytics_overview_ties_are_broken_by_oldest_link_first(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    created_at = local_dt(2026, 12, 1, 9)
    older = create_link(
        alice,
        code="TIEOLD1",
        created_at=created_at - timedelta(days=2),
    )
    middle = create_link(
        alice,
        code="TIEMID1",
        created_at=created_at - timedelta(days=1),
    )
    newer = create_link(alice, code="TIENEW1", created_at=created_at)
    for link in (newer, older, middle):
        add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(analytics_url({"range": "7d"}))

    assert [link["short_code"] for link in response.context["top_links"]] == [
        "TIEOLD1",
        "TIEMID1",
        "TIENEW1",
    ]


def test_analytics_overview_uses_click_rows_for_range_and_click_count_for_lifetime(
    client, monkeypatch
):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="HYBRID1")
    add_click_at(link, local_dt(2026, 11, 1, 10))
    add_click_at(link, local_dt(2026, 11, 2, 10))
    add_click_at(link, local_dt(2026, 11, 3, 10))
    add_click_at(link, local_dt(2026, 12, 23, 10))
    add_click_at(link, local_dt(2026, 12, 23, 11))

    response = client.get(analytics_url({"range": "7d"}))
    top_link = response.context["top_links"][0]

    assert response.context["period_total_clicks"] == 2
    assert top_link["clicks"] == 2
    assert top_link["lifetime_clicks"] == 5
    assert top_link["share_percent"] == 100.0
    link.refresh_from_db()
    assert link.click_count == 5


def test_analytics_overview_escapes_user_controlled_destination(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(
        alice,
        code="XSSANAL",
        destination="https://example.com/?q=<script>alert(1)</script>",
    )
    add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content


def test_analytics_overview_preset_active_state(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    active = re.search(r'<a\b[^>]*href="/dashboard/analytics/\?range=7d"[^>]*>', content)
    other = re.search(r'<a\b[^>]*href="/dashboard/analytics/\?range=30d"[^>]*>', content)
    assert active is not None
    assert other is not None
    assert "is-active" in active.group(0)
    assert 'aria-current="true"' in active.group(0)
    assert "is-active" not in other.group(0)
    assert "aria-current" not in other.group(0)
    assert content.count("dashboard-preset is-active") == 1


def test_analytics_overview_uses_constant_queries_for_preset(
    client, monkeypatch, django_assert_num_queries
):
    freeze_today(monkeypatch)
    alice = login_user(client)
    for index in range(6):
        link = create_link(alice, code=f"QCONST{index}")
        add_click_at(link, local_dt(2026, 12, 23, 10))

    with django_assert_num_queries(4):
        response = client.get(analytics_url({"range": "30d"}))

    assert response.status_code == 200


def test_analytics_overview_uses_constant_queries_for_all_time(
    client, monkeypatch, django_assert_num_queries
):
    freeze_today(monkeypatch)
    alice = login_user(client)
    for index in range(4):
        link = create_link(alice, code=f"QALL00{index}")
        add_click_at(link, local_dt(2026, 12, 23, 10))

    with django_assert_num_queries(5):
        response = client.get(analytics_url({"range": "all"}))

    assert response.status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_analytics_overview_rejects_unsafe_methods(client, monkeypatch, method):
    freeze_today(monkeypatch)
    login_user(client)

    response = getattr(client, method)(reverse("dashboard:analytics"))

    assert response.status_code == 405


# Chart.js visualizations and accessible fallbacks

CHARTJS_URL = "https://cdn.jsdelivr.net/npm/chart.js@4.6.4/dist/chart.umd.min.js"
CHARTJS_SRI = "sha384-QNblkbyxBIEDBeWMlGbRmPym07awAt0w3j/IL6gBfgQ85NJYarUUYonyyUpT8zPS"


def test_analytics_overview_loads_pinned_chartjs_only_on_analytics_pages(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="CHART01")
    add_click_at(link, local_dt(2026, 12, 23, 10))

    analytics_response = client.get(analytics_url({"range": "7d"}))
    analytics_content = analytics_response.content.decode()
    chart_tag = re.search(
        r'<script\b[^>]*src="https://cdn\.jsdelivr\.net/npm/chart\.js@4\.6\.4/'
        r'dist/chart\.umd\.min\.js"[^>]*>',
        analytics_content,
    )
    dashboard_script_tag = re.search(
        r'<script\b[^>]*src="/static/js/dashboard\.js"[^>]*>',
        analytics_content,
    )

    assert analytics_response.status_code == 200
    assert chart_tag is not None
    assert dashboard_script_tag is not None
    assert f'src="{CHARTJS_URL}"' in chart_tag.group(0)
    assert f'integrity="{CHARTJS_SRI}"' in chart_tag.group(0)
    assert 'crossorigin="anonymous"' in chart_tag.group(0)
    assert "defer" in chart_tag.group(0)
    assert "defer" in dashboard_script_tag.group(0)
    assert analytics_content.index("chart.umd.min.js") < analytics_content.index(
        "/static/js/dashboard.js"
    )

    for url in (
        reverse("home"),
        reverse("dashboard:overview"),
        reverse("shortener:list"),
        reverse("accounts:profile"),
    ):
        content = client.get(url).content.decode()
        assert "chart.umd.min.js" not in content
        assert "/static/js/dashboard.js" not in content


def test_analytics_overview_renders_chart_payloads_summaries_and_fallbacks(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="CHART02")
    add_click_at(link, local_dt(2026, 12, 19, 10))
    add_click_at(link, local_dt(2026, 12, 19, 11))
    add_click_at(link, local_dt(2026, 12, 24, 10))

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()
    trend_payload = extract_json_script(content, "click-trend-data")
    distribution_payload = extract_json_script(content, "click-distribution-data")

    assert response.status_code == 200
    assert response.context["trend_chart"] == {
        "labels": [
            "Dec 18",
            "Dec 19",
            "Dec 20",
            "Dec 21",
            "Dec 22",
            "Dec 23",
            "Dec 24",
        ],
        "values": [0, 2, 0, 0, 0, 0, 1],
    }
    assert response.context["distribution_chart"] == {
        "labels": ["/CHART02"],
        "values": [3],
    }
    assert trend_payload == response.context["trend_chart"]
    assert distribution_payload == response.context["distribution_chart"]
    assert response.context["trend_summary"] == (
        "3 clicks across 7 days, peaking at 2 clicks on Dec 19, 2026."
    )
    assert response.context["distribution_summary"] == (
        "Click distribution: /CHART02: 3 clicks (100.0%)."
    )
    assert 'id="click-trend-chart"' in content
    assert 'id="click-distribution-chart"' in content
    assert content.count('role="img"') == 2
    assert 'aria-describedby="click-trend-summary"' in content
    assert 'aria-describedby="click-distribution-summary"' in content
    assert 'id="click-trend-summary"' in content
    assert 'id="click-distribution-summary"' in content
    assert "3 clicks across 7 days, peaking at 2 clicks on Dec 19, 2026." in content
    assert "Click distribution: /CHART02: 3 clicks (100.0%)." in content
    assert "data-chart-fallback hidden" in content
    assert "The interactive chart could not be displayed." in content
    assert "View click trend data table" in content
    assert "Dec 19, 2026" in content
    assert content.count('type="application/json"') == 2


def test_analytics_overview_renders_monthly_chart_payloads(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="CHART03")
    add_click_at(link, local_dt(2026, 9, 25, 10))
    add_click_at(link, local_dt(2026, 12, 24, 9))

    response = client.get(analytics_url({"range": "all"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["trend_chart"] == {
        "labels": ["Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026"],
        "values": [1, 0, 0, 1],
    }
    assert extract_json_script(content, "click-trend-data") == {
        "labels": ["Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026"],
        "values": [1, 0, 0, 1],
    }
    assert response.context["trend_summary"] == (
        "2 clicks across 4 months, peaking at 1 click in September 2026."
    )


def test_analytics_overview_empty_state_omits_charts_and_payloads(client, monkeypatch):
    freeze_today(monkeypatch)
    login_user(client)

    response = client.get(reverse("dashboard:analytics"))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["trend_summary"] == ""
    assert response.context["distribution_summary"] == ""
    assert "click-trend-chart" not in content
    assert "click-distribution-chart" not in content
    assert "click-trend-data" not in content
    assert "click-distribution-data" not in content
    assert "data-chart-container" not in content
    assert 'type="application/json"' not in content
    assert "The interactive chart could not be displayed." not in content


def test_analytics_overview_empty_period_omits_charts(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="CHART04")
    add_click_at(link, local_dt(2025, 1, 5, 10))

    response = client.get(analytics_url({"range": "30d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 0
    assert "click-trend-chart" not in content
    assert "click-distribution-chart" not in content
    assert "click-trend-data" not in content
    assert "No clicks in this range." in content


def test_analytics_overview_chart_payloads_are_escaped_by_json_script(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="<b>1234")
    add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(analytics_url({"range": "7d"}))
    content = response.content.decode()
    distribution_payload = extract_json_script(content, "click-distribution-data")

    assert response.status_code == 200
    assert "<b>1234" not in content
    assert "&lt;b&gt;1234" in content
    assert "\\u003Cb\\u003E1234" in content
    assert distribution_payload == {"labels": ["/<b>1234"], "values": [1]}


def test_dashboard_js_is_discoverable_and_defensive():
    script_path = finders.find("js/dashboard.js")

    assert script_path is not None
    source = Path(script_path).read_text(encoding="utf-8")

    assert "JSON.parse(element.textContent)" in source
    assert "window.Chart" in source
    assert "prefers-reduced-motion" in source
    assert "reducedMotion ? false" in source
    assert "data-chart-fallback" in source
    assert "fallback.hidden = false" in source
    assert "canvas.hidden = true" in source
    assert "maintainAspectRatio: false" in source
    assert 'querySelectorAll(".dashboard-chart__canvas")' in source
    assert "catch {" in source
    assert "innerHTML" not in source


def test_trend_summary_handles_single_bucket_and_pluralization():
    series = [
        {
            "date": "2026-12-20",
            "label": "Dec 20",
            "full_label": "Dec 20, 2026",
            "count": 1,
        }
    ]

    summary = get_trend_summary(series, 1, "day")

    assert summary == "1 click across 1 day, peaking at 1 click on Dec 20, 2026."


def test_distribution_summary_handles_single_click_and_other_bucket():
    distribution = [
        {
            "label": "/ALPHA01",
            "clicks": 1,
            "share_percent": 50.0,
            "is_other": False,
        },
        {
            "label": "Other links",
            "clicks": 1,
            "share_percent": 50.0,
            "is_other": True,
        },
    ]

    summary = get_distribution_summary(distribution, 2)

    assert summary == (
        "Click distribution: /ALPHA01: 1 click (50.0%); Other links: 1 click (50.0%)."
    )


# Individual link analytics


def test_link_analytics_url_resolves():
    assert reverse("dashboard:link-detail", args=[42]) == "/dashboard/links/42/"


def test_link_analytics_requires_login(client):
    alice = create_user()
    link = create_link(alice, code="PRIVATE")

    response = client.get(reverse("dashboard:link-detail", args=[link.pk]))

    assert response.status_code == 302
    assert response["Location"] == (f"/accounts/login/?next=/dashboard/links/{link.pk}/")


def test_link_analytics_returns_404_for_other_users_link(client):
    login_user(client)
    bob = create_user(username="bob")
    bob_link = create_link(
        bob,
        code="BOBLINK",
        destination="https://example.com/bob-secret",
    )
    add_click_at(bob_link, local_dt(2026, 12, 23, 10))

    response = client.get(reverse("dashboard:link-detail", args=[bob_link.pk]))
    content = response.content.decode()

    assert response.status_code == 404
    assert "https://example.com/bob-secret" not in content
    assert "/BOBLINK" not in content


def test_link_analytics_returns_404_for_missing_link(client):
    login_user(client)

    response = client.get(reverse("dashboard:link-detail", args=[999999]))

    assert response.status_code == 404


def test_link_analytics_renders_with_base_template_and_link_details(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(
        alice,
        code="DETAIL1",
        destination="https://example.com/detail-page",
        created_at=local_dt(2026, 12, 1, 9),
    )
    add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(reverse("dashboard:link-detail", args=[link.pk]))
    template_names = [template.name for template in response.templates]
    content = response.content.decode()

    assert response.status_code == 200
    assert "dashboard/link_analytics.html" in template_names
    assert "base.html" in template_names
    assert "/DETAIL1 performance." in content
    assert "Link details" in content
    assert "https://example.com/detail-page" in content
    assert "Dec 1, 2026" in content
    assert "Filter link analytics" in content
    assert "Clicks in range" in content
    assert "Lifetime clicks" in content
    assert "Peak day" in content
    assert "Clicks over time" in content
    assert "Recent click activity" in content
    assert f'href="{reverse("dashboard:analytics")}"' in content
    assert f'href="{reverse("shortener:edit", args=[link.pk])}"' in content
    assert metric_value(content, "Clicks in range") == "1"
    assert metric_value(content, "Lifetime clicks") == "1"
    assert metric_value(content, "Peak day") == "Dec 23"


def test_link_analytics_uses_click_count_for_lifetime_and_click_rows_for_range(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="HYBRID2")
    add_click_at(link, local_dt(2026, 12, 23, 10))
    add_click_at(link, local_dt(2026, 12, 23, 11))
    add_click_at(link, local_dt(2026, 11, 1, 10))
    add_click_at(link, local_dt(2026, 11, 2, 10))
    ShortURL.objects.filter(pk=link.pk).update(click_count=9)
    link.refresh_from_db()

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 2
    assert response.context["link"].click_count == 9
    assert len(response.context["recent_clicks"]) == 2
    assert metric_value(content, "Clicks in range") == "2"
    assert metric_value(content, "Lifetime clicks") == "9"
    assert metric_value(content, "Peak day") == "Dec 23"
    assert "2 clicks in this day" in content


def test_link_analytics_scopes_to_selected_link_and_owner(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    selected = create_link(
        alice,
        code="SEL0001",
        destination="https://example.com/selected-link",
    )
    add_click_at(selected, local_dt(2026, 12, 23, 10))
    add_click_at(selected, local_dt(2026, 12, 23, 11))
    other = create_link(
        alice,
        code="OTHER01",
        destination="https://example.com/other-link",
    )
    for hour in range(5):
        add_click_at(other, local_dt(2026, 12, 23, 12 + hour))
    bob = create_user(username="bob")
    bob_link = create_link(
        bob,
        code="BOBLINK",
        destination="https://example.com/bob-only",
    )
    for hour in range(7):
        add_click_at(bob_link, local_dt(2026, 12, 23, 8 + hour))

    response = client.get(link_analytics_url(selected, {"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 2
    assert sum(point["count"] for point in response.context["trend_series"]) == 2
    assert len(response.context["recent_clicks"]) == 2
    assert metric_value(content, "Clicks in range") == "2"
    assert metric_value(content, "Lifetime clicks") == "2"
    assert "https://example.com/selected-link" in content
    assert "https://example.com/other-link" not in content
    assert "/OTHER01" not in content
    assert "https://example.com/bob-only" not in content
    assert "/BOBLINK" not in content


def test_link_analytics_default_range_is_30_days_and_marks_active_preset(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="DEFAULT")
    add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(reverse("dashboard:link-detail", args=[link.pk]))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "30d"
    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert len(response.context["trend_series"]) == 30
    active = re.search(
        rf'<a\b[^>]*href="/dashboard/links/{link.pk}/\?range=30d"[^>]*>',
        content,
    )
    assert active is not None
    assert "is-active" in active.group(0)
    assert 'aria-current="true"' in active.group(0)
    assert content.count("dashboard-preset is-active") == 1


@pytest.mark.parametrize(("range_name", "days"), [("7d", 7), ("30d", 30), ("90d", 90)])
def test_link_analytics_preset_ranges_are_inclusive(client, monkeypatch, range_name, days):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="PRESETS")

    response = client.get(link_analytics_url(link, {"range": range_name}))
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == range_name
    assert date_range.start_date == date(2026, 12, 24) - timedelta(days=days - 1)
    assert date_range.end_date == date(2026, 12, 24)
    assert len(response.context["trend_series"]) == days


def test_link_analytics_valid_custom_range(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="CUSTOM1")
    add_click_at(link, local_dt(2026, 12, 5, 10))

    response = client.get(link_analytics_url(link, {"start": "2026-12-01", "end": "2026-12-10"}))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "custom"
    assert date_range.is_custom is True
    assert date_range.notice == ""
    assert date_range.start_date == date(2026, 12, 1)
    assert date_range.end_date == date(2026, 12, 10)
    assert response.context["period_total_clicks"] == 1
    assert response.context["custom_start"] == "2026-12-01"
    assert response.context["custom_end"] == "2026-12-10"
    assert 'value="2026-12-01"' in content
    assert 'value="2026-12-10"' in content
    assert f'action="/dashboard/links/{link.pk}/"' in content
    assert "dashboard-preset is-active" not in content


@pytest.mark.parametrize(
    ("params", "notice_fragment"),
    [
        ({"range": "bogus"}, "Unknown date range"),
        ({"start": "2026-12-01"}, "Enter both a start date and an end date"),
        ({"start": "2026-12-10", "end": "2026-12-01"}, "on or before"),
        ({"start": "2026-12-01", "end": "2026-12-25"}, "cannot be in the future"),
        ({"start": "2025-12-23", "end": "2026-12-24"}, "at most 366 days"),
        ({"start": "2026-02-30", "end": "2026-03-01"}, "YYYY-MM-DD"),
    ],
)
def test_link_analytics_invalid_filters_fall_back_with_inline_notice(
    client, monkeypatch, params, notice_fragment
):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="BADFILT")

    response = client.get(link_analytics_url(link, params))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "30d"
    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert notice_fragment in date_range.notice
    assert 'role="alert"' in content
    assert notice_fragment in content
    assert response.context["custom_start"] == ""
    assert response.context["custom_end"] == ""
    assert len(response.context["trend_series"]) == 30


def test_link_analytics_invalid_filter_input_is_not_echoed(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="SAFEFIL")

    response = client.get(
        reverse("dashboard:link-detail", args=[link.pk])
        + "?start=%3Cscript%3Ealert(1)%3C/script%3E&end=2026-12-10"
    )
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "alert(1)" not in content
    assert response.context["date_range"].selected == "30d"
    assert "YYYY-MM-DD" in content


def test_link_analytics_empty_state_without_clicks(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="NOCLICK")

    response = client.get(reverse("dashboard:link-detail", args=[link.pk]))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 0
    assert response.context["peak"] is None
    assert response.context["recent_clicks"] == []
    assert metric_value(content, "Clicks in range") == "0"
    assert metric_value(content, "Lifetime clicks") == "0"
    assert metric_value(content, "Peak day") == "&mdash;"
    assert "No clicks recorded yet." in content
    assert "No clicks in this range." not in content
    assert "View click trend data table" not in content
    assert "Recent click activity" not in content
    assert "click-trend-chart" not in content
    assert "click-trend-data" not in content
    assert f'href="{reverse("dashboard:analytics")}"' in content


def test_link_analytics_empty_state_with_clicks_outside_range(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="OLDCICK")
    add_click_at(link, local_dt(2025, 1, 5, 10))

    response = client.get(link_analytics_url(link, {"range": "30d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 0
    assert response.context["link"].click_count == 1
    assert metric_value(content, "Clicks in range") == "0"
    assert metric_value(content, "Lifetime clicks") == "1"
    assert "No clicks in this range." in content
    assert "No clicks recorded yet." not in content
    assert f'href="/dashboard/links/{link.pk}/?range=all"' in content
    assert "View click trend data table" not in content
    assert "Recent click activity" not in content


def test_link_analytics_empty_state_without_clicks_in_all_time(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="ALLEMPT")

    response = client.get(link_analytics_url(link, {"range": "all"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["date_range"].selected == "all"
    assert response.context["period_total_clicks"] == 0
    assert "No clicks recorded yet." in content
    assert "No clicks in this range." not in content


def test_link_analytics_respects_local_day_boundaries_and_timezone(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="TZLINK1")
    add_click_at(link, datetime(2026, 12, 19, 17, 59, 59, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 19, 18, 0, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 20, 17, 59, 59, tzinfo=UTC))
    add_click_at(link, datetime(2026, 12, 20, 18, 0, tzinfo=UTC))

    response = client.get(link_analytics_url(link, {"start": "2026-12-20", "end": "2026-12-20"}))
    content = response.content.decode()
    series = response.context["trend_series"]

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 2
    assert len(series) == 1
    assert series[0]["date"] == "2026-12-20"
    assert series[0]["full_label"] == "Dec 20, 2026"
    assert series[0]["count"] == 2
    assert metric_value(content, "Clicks in range") == "2"
    assert metric_value(content, "Lifetime clicks") == "4"
    assert metric_value(content, "Peak day") == "Dec 20"
    assert content.count('<time datetime="') == 2
    assert "2026-12-20T00:00:00+06:00" in content
    assert "2026-12-20T23:59:59+06:00" in content
    assert "Asia/Dhaka" in content
    assert "Times are shown in Asia/Dhaka." in content


def test_link_analytics_renders_trend_chart_table_and_scripts(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="CHARTLD")
    add_click_at(link, local_dt(2026, 12, 19, 10))
    add_click_at(link, local_dt(2026, 12, 19, 11))
    add_click_at(link, local_dt(2026, 12, 24, 10))

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    content = response.content.decode()
    payload = extract_json_script(content, "click-trend-data")

    assert response.status_code == 200
    assert [point["date"] for point in response.context["trend_series"]] == [
        "2026-12-18",
        "2026-12-19",
        "2026-12-20",
        "2026-12-21",
        "2026-12-22",
        "2026-12-23",
        "2026-12-24",
    ]
    assert [point["count"] for point in response.context["trend_series"]] == [
        0,
        2,
        0,
        0,
        0,
        0,
        1,
    ]
    assert response.context["trend_chart"] == {
        "labels": [
            "Dec 18",
            "Dec 19",
            "Dec 20",
            "Dec 21",
            "Dec 22",
            "Dec 23",
            "Dec 24",
        ],
        "values": [0, 2, 0, 0, 0, 0, 1],
    }
    assert payload == response.context["trend_chart"]
    assert response.context["trend_summary"] == (
        "3 clicks across 7 days, peaking at 2 clicks on Dec 19, 2026."
    )
    assert 'id="click-trend-chart"' in content
    assert 'id="click-trend-summary"' in content
    assert 'role="img"' in content
    assert content.count('role="img"') == 1
    assert "View click trend data table" in content
    assert re.search(
        r'<th scope="row">Dec 19, 2026</th>\s*<td class="text-end">2</td>',
        content,
    )
    assert re.search(
        r'<th scope="row">Dec 20, 2026</th>\s*<td class="text-end">0</td>',
        content,
    )
    assert f'src="{CHARTJS_URL}"' in content
    assert f'integrity="{CHARTJS_SRI}"' in content
    assert 'src="/static/js/dashboard.js"' in content
    assert content.index("chart.umd.min.js") < content.index("/static/js/dashboard.js")
    assert "click-distribution-chart" not in content
    assert "click-distribution-data" not in content


def test_link_analytics_all_time_long_span_uses_monthly_buckets_and_peak_month(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="MONTHLD")
    add_click_at(link, local_dt(2026, 9, 25, 10))
    add_click_at(link, local_dt(2026, 12, 24, 9))

    response = client.get(link_analytics_url(link, {"range": "all"}))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "all"
    assert date_range.start_date == date(2026, 9, 25)
    assert date_range.granularity == "month"
    assert [point["label"] for point in response.context["trend_series"]] == [
        "Sep 2026",
        "Oct 2026",
        "Nov 2026",
        "Dec 2026",
    ]
    assert [point["count"] for point in response.context["trend_series"]] == [1, 0, 0, 1]
    assert response.context["peak_label"] == "Peak month"
    assert metric_value(content, "Peak month") == "Sep 2026"
    assert "1 click in this month" in content
    assert "Monthly totals" in content
    assert "September 2026" in content


def test_link_analytics_peak_tie_uses_earliest_period(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="PEAKTIE")
    add_click_at(link, local_dt(2026, 12, 22, 10))
    add_click_at(link, local_dt(2026, 12, 22, 11))
    add_click_at(link, local_dt(2026, 12, 23, 10))
    add_click_at(link, local_dt(2026, 12, 23, 11))

    response = client.get(link_analytics_url(link, {"range": "7d"}))

    assert response.context["peak"]["date"] == "2026-12-22"
    assert response.context["peak"]["count"] == 2


def test_link_analytics_recent_clicks_are_latest_ten_newest_first(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="RECENT1")
    base = local_dt(2026, 12, 23, 10)
    created = []
    for minutes in range(12):
        created.append(add_click_at(link, base + timedelta(minutes=minutes)))

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    content = response.content.decode()
    recent_pks = [click.pk for click in response.context["recent_clicks"]]

    assert len(recent_pks) == 10
    assert recent_pks == [click.pk for click in reversed(created[2:])]
    assert content.count('<time datetime="') == 10
    newest = content.index("Dec 23, 2026, 10:11 AM")
    oldest_shown = content.index("Dec 23, 2026, 10:02 AM")
    assert newest < oldest_shown
    assert "Dec 23, 2026, 10:01 AM" not in content
    assert "Dec 23, 2026, 10:00 AM" not in content


def test_link_analytics_recent_clicks_order_same_timestamp_by_pk(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="TIEPK01")
    same_time = local_dt(2026, 12, 23, 10)
    first = add_click_at(link, same_time)
    second = add_click_at(link, same_time)

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    recent_pks = [click.pk for click in response.context["recent_clicks"]]

    assert recent_pks == [second.pk, first.pk]


def test_link_analytics_recent_clicks_are_scoped_to_selected_range(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="RANGECL")
    inside = add_click_at(link, local_dt(2026, 12, 23, 10))
    add_click_at(link, local_dt(2026, 11, 1, 10))

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    recent_pks = [click.pk for click in response.context["recent_clicks"]]

    assert recent_pks == [inside.pk]


def test_link_analytics_escapes_user_controlled_destination_and_code(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(
        alice,
        code="<b>1234",
        destination="https://example.com/?q=<script>alert(1)</script>",
    )
    add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    content = response.content.decode()
    payload = extract_json_script(content, "click-trend-data")

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "<b>1234" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content
    assert "&lt;b&gt;1234 performance." in content
    assert payload["values"] == [0, 0, 0, 0, 0, 1, 0]


def test_link_analytics_uses_constant_queries_for_preset(
    client, monkeypatch, django_assert_num_queries
):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="QLINK01")
    for minutes in range(12):
        add_click_at(link, local_dt(2026, 12, 23, 10) + timedelta(minutes=minutes))
    other = create_link(alice, code="QLINK02")
    for minutes in range(4):
        add_click_at(other, local_dt(2026, 12, 23, 12) + timedelta(minutes=minutes))

    with django_assert_num_queries(5):
        response = client.get(link_analytics_url(link, {"range": "30d"}))

    assert response.status_code == 200


def test_link_analytics_uses_constant_queries_for_all_time(
    client, monkeypatch, django_assert_num_queries
):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="QLINK03")
    for minutes in range(4):
        add_click_at(link, local_dt(2026, 12, 23, 10) + timedelta(minutes=minutes))

    with django_assert_num_queries(6):
        response = client.get(link_analytics_url(link, {"range": "all"}))

    assert response.status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_link_analytics_rejects_unsafe_methods(client, monkeypatch, method):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="NOPOST1")

    response = getattr(client, method)(reverse("dashboard:link-detail", args=[link.pk]))

    assert response.status_code == 405


def test_link_list_shows_analytics_action_for_owned_links(client):
    alice = login_user(client)
    own_link = create_link(alice, code="LISTANA")
    bob = create_user(username="bob")
    bob_link = create_link(bob, code="BOBLIST")

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    analytics_href = reverse("dashboard:link-detail", args=[own_link.pk])
    analytics_anchor = re.search(
        rf'<a\b[^>]*href="{re.escape(analytics_href)}"[^>]*>.*?</a>',
        content,
        re.DOTALL,
    )
    assert analytics_anchor is not None
    assert 'aria-label="View analytics for /LISTANA"' in analytics_anchor.group(0)
    assert "Analytics" in analytics_anchor.group(0)
    assert f'href="/dashboard/links/{bob_link.pk}/"' not in content
    assert f'href="{reverse("shortener:edit", args=[own_link.pk])}"' in content
    assert f'href="{reverse("shortener:delete", args=[own_link.pk])}"' in content


# Dashboard navigation and live UI integration


def extract_header(content):
    match = re.search(r"<header\b.*?</header>", content, re.DOTALL)
    assert match is not None, "Expected the shared navigation header"
    return match.group(0)


def find_header_anchor(header, href, text=None):
    pattern = rf'<a\b[^>]*\bhref="{re.escape(href)}"[^>]*>.*?</a>'
    for match in re.finditer(pattern, header, re.DOTALL):
        anchor = match.group(0)
        if text is None or anchor.endswith(f">{text}</a>"):
            return anchor
    raise AssertionError(f"Expected a header link to {href} with text {text}")


def test_authenticated_navigation_shows_dashboard_active_on_dashboard_pages(client, monkeypatch):
    freeze_today(monkeypatch)
    alice = login_user(client)
    link = create_link(alice, code="NAVLINK")
    pages = [
        reverse("dashboard:overview"),
        reverse("dashboard:analytics"),
        reverse("dashboard:link-detail", args=[link.pk]),
    ]

    for page_url in pages:
        response = client.get(page_url)
        assert response.status_code == 200
        header = extract_header(response.content.decode())
        dashboard_anchor = find_header_anchor(header, "/dashboard/", text="Dashboard")
        dashboard_tag = dashboard_anchor.split(">", 1)[0]
        links_tag = find_header_anchor(header, "/links/").split(">", 1)[0]

        assert 'class="nav-link active"' in dashboard_tag
        assert 'aria-current="page"' in dashboard_tag
        assert 'class="nav-link"' in links_tag
        assert "aria-current" not in links_tag
        assert header.count('aria-current="page"') == 1


def test_dashboard_navigation_is_inactive_on_non_dashboard_pages(client):
    alice = login_user(client)
    create_link(alice, code="OTHER001")
    pages = [
        reverse("home"),
        reverse("accounts:profile"),
        reverse("shortener:list"),
    ]

    for page_url in pages:
        response = client.get(page_url)
        assert response.status_code == 200
        header = extract_header(response.content.decode())
        dashboard_tag = find_header_anchor(header, "/dashboard/", text="Dashboard").split(">", 1)[0]

        assert 'class="nav-link"' in dashboard_tag
        assert "active" not in dashboard_tag
        assert "aria-current" not in dashboard_tag
        assert header.count('aria-current="page"') == 1


def test_anonymous_navigation_hides_dashboard_entry(client):
    header = extract_header(client.get(reverse("home")).content.decode())

    assert "/dashboard/" not in header
    assert ">Dashboard</a>" not in header


@pytest.mark.parametrize(
    "route_name",
    ["dashboard:overview", "shortener:list"],
)
def test_dashboard_and_list_headers_link_to_analytics_overview(client, route_name):
    login_user(client)

    content = client.get(reverse(route_name)).content.decode()

    assert 'href="/dashboard/analytics/"' in content
    assert "View analytics" in content
