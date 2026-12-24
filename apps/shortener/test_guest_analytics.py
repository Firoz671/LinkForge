"""Tests for guest library lifetime totals and owner-scoped link analytics."""

import json
import re
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.guest import GUEST_TOKEN_SESSION_KEY
from apps.accounts.models import GuestProfile
from apps.shortener.models import Click, ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Quartz-Meadow-58-Lantern"
DESTINATION = "https://example.com/guest-analytics"
CHARTJS_URL = "https://cdn.jsdelivr.net/npm/chart.js@4.6.4/dist/chart.umd.min.js"
CHARTJS_SRI = "sha384-QNblkbyxBIEDBeWMlGbRmPym07awAt0w3j/IL6gBfgQ85NJYarUUYonyyUpT8zPS"


def create_user(username="alice", email="alice@example.com"):
    return User.objects.create_user(
        username=username,
        email=email,
        password=PASSWORD,
    )


def create_link(
    owner,
    *,
    code="Guest01",
    destination=DESTINATION,
    click_count=0,
):
    return ShortURL.objects.create(
        owner=owner,
        destination_url=destination,
        short_code=code,
        click_count=click_count,
    )


def create_guest(client, *, code="Guest01", destination=DESTINATION):
    with patch("apps.shortener.models.generate_short_code", return_value=code):
        response = client.post(
            reverse("shortener:create"),
            {"destination_url": destination},
        )
    assert response.status_code == 302
    assert response["Location"] == "/links/"
    link = ShortURL.objects.select_related("owner").get(short_code=code)
    profile = GuestProfile.objects.select_related("user").get(user=link.owner)
    return profile, link


def add_click_at(link, clicked_at):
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


def link_analytics_url(link, params=None):
    url = reverse("shortener:analytics", args=[link.pk])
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


def extract_header(content):
    match = re.search(r"<header\b.*?</header>", content, re.DOTALL)
    assert match is not None
    return match.group(0)


def find_header_anchor(header, href, text=None):
    pattern = rf'<a\b[^>]*\bhref="{re.escape(href)}"[^>]*>.*?</a>'
    for match in re.finditer(pattern, header, re.DOTALL):
        anchor = match.group(0)
        if text is None or anchor.endswith(f">{text}</a>"):
            return anchor
    raise AssertionError(f"Expected a header link to {href} with text {text}")


def backdate_guest(profile, *, client=None):
    now = timezone.now()
    profile.last_seen_at = now - timedelta(days=10)
    profile.expires_at = now + timedelta(days=2)
    profile.save(update_fields=["last_seen_at", "expires_at"])
    if client is not None:
        session = client.session
        session.set_expiry(60)
        session.save()


def assert_guest_ttl_refreshed(profile, *, client):
    now = timezone.now()
    profile.refresh_from_db()
    assert profile.last_seen_at >= now - timedelta(seconds=5)
    assert now + timedelta(days=29) < profile.expires_at < now + timedelta(days=31)
    assert client.session.get_expiry_age() > 29 * 24 * 60 * 60


# Guest analytics routing and ownership


def test_shortener_link_analytics_url_resolves():
    assert reverse("shortener:analytics", args=[42]) == "/links/42/analytics/"


def test_guest_analytics_redirects_anonymous_without_guest_to_login(client):
    owner = create_user()
    link = create_link(owner, code="RegLink")
    target = reverse("shortener:analytics", args=[link.pk])
    client.logout()

    response = client.get(target)

    assert response.status_code == 302
    assert response["Location"] == f"/accounts/login/?next={target}"


def test_guest_analytics_renders_owner_scoped_page_with_guest_navigation(client, monkeypatch):
    freeze_today(monkeypatch)
    registered = create_user()
    create_link(
        registered,
        code="RegLink",
        destination="https://example.com/registered-secret",
    )
    other_guest_client = Client()
    create_guest(
        other_guest_client,
        code="Other01",
        destination="https://example.com/other-guest-secret",
    )
    profile, link = create_guest(
        client,
        code="Guest01",
        destination="https://example.com/guest-owned",
    )
    add_click_at(link, local_dt(2026, 12, 23, 10))
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.get(link_analytics_url(link))
    template_names = [template.name for template in response.templates]
    content = response.content.decode()
    header = extract_header(content)

    assert response.status_code == 200
    assert "dashboard/link_analytics.html" in template_names
    assert "base.html" in template_names
    assert response.context["guest_analytics"] is True
    assert response.context["link"] == link
    assert response.context["period_total_clicks"] == 1
    assert "/Guest01 performance." in content
    assert "See how this guest link performs over time." in content
    assert "https://example.com/guest-owned" in content
    assert "https://example.com/registered-secret" not in content
    assert "https://example.com/other-guest-secret" not in content
    assert "/Other01" not in content
    assert "/RegLink" not in content
    assert "Your links" in content
    assert 'href="/links/"' in content
    assert f'href="{reverse("shortener:edit", args=[link.pk])}"' in content
    assert 'href="/dashboard/analytics/"' not in content
    assert 'href="/dashboard/"' not in content
    assert f'action="/links/{link.pk}/analytics/"' in content
    assert raw_token not in content
    for template_response in response.templates:
        assert raw_token not in str(template_response)
    links_anchor = find_header_anchor(header, "/links/", text="Links")
    assert 'class="nav-link active"' in links_anchor.split(">", 1)[0]
    assert 'aria-current="page"' in links_anchor.split(">", 1)[0]
    assert ">Dashboard</a>" not in header
    assert profile.token_hash not in content


def test_guest_analytics_returns_404_for_foreign_guest_and_registered_links(client):
    create_guest(client, code="Guest01")
    other_guest_client = Client()
    _, other_guest_link = create_guest(
        other_guest_client,
        code="Other01",
        destination="https://example.com/other-secret",
    )
    registered = create_user()
    registered_link = create_link(
        registered,
        code="Reg1234",
        destination="https://example.com/registered-secret",
    )
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    for link, secret in (
        (other_guest_link, "https://example.com/other-secret"),
        (registered_link, "https://example.com/registered-secret"),
    ):
        response = client.get(reverse("shortener:analytics", args=[link.pk]))
        content = response.content.decode()
        assert response.status_code == 404
        assert secret not in content
        assert link.short_code not in content

    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token


def test_guest_analytics_returns_404_for_missing_link(client):
    create_guest(client)

    response = client.get(reverse("shortener:analytics", args=[999999]))

    assert response.status_code == 404


def test_authenticated_user_cannot_access_guest_analytics_for_guest_link(client):
    guest_client = Client()
    _, guest_link = create_guest(guest_client, code="Guest01")
    user = create_user()
    client.force_login(user)

    response = client.get(reverse("shortener:analytics", args=[guest_link.pk]))

    assert response.status_code == 404
    assert "https://example.com/guest-analytics" not in response.content.decode()


def test_registered_owner_can_use_shortener_analytics_route_for_own_link(client, monkeypatch):
    freeze_today(monkeypatch)
    user = create_user()
    link = create_link(user, code="RegOwn1")
    add_click_at(link, local_dt(2026, 12, 23, 10))
    client.force_login(user)

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 1
    assert response.context["guest_analytics"] is False
    assert "Analytics overview" in content
    assert 'href="/dashboard/analytics/"' in content


def test_expired_guest_analytics_redirects_to_login_and_clears_token(client):
    profile, link = create_guest(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    profile.expires_at = timezone.now() - timedelta(seconds=1)
    profile.save(update_fields=["expires_at"])
    target = reverse("shortener:analytics", args=[link.pk])

    response = client.get(target)

    assert response.status_code == 302
    assert response["Location"] == f"/accounts/login/?next={target}"
    assert GUEST_TOKEN_SESSION_KEY not in client.session
    assert raw_token
    assert ShortURL.objects.filter(pk=link.pk).exists()


def test_invalid_guest_analytics_token_is_cleared_and_redirects_to_login(client):
    session = client.session
    session[GUEST_TOKEN_SESSION_KEY] = "not-a-real-guest-token"
    session.save()
    target = reverse("shortener:analytics", args=[1])

    response = client.get(target)

    assert response.status_code == 302
    assert response["Location"] == f"/accounts/login/?next={target}"
    assert GUEST_TOKEN_SESSION_KEY not in client.session


def test_guest_analytics_refreshes_sliding_ttl_and_session_expiry(client):
    profile, link = create_guest(client)
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]
    backdate_guest(profile, client=client)

    response = client.get(link_analytics_url(link))

    assert response.status_code == 200
    assert_guest_ttl_refreshed(profile, client=client)
    assert client.session[GUEST_TOKEN_SESSION_KEY] == raw_token


def test_guest_analytics_failures_and_unsafe_methods_do_not_refresh_ttl(client):
    profile, link = create_guest(client)
    registered = create_user()
    foreign = create_link(registered, code="Foreign")
    now = timezone.now()
    short_expiry = now + timedelta(days=1)
    profile.last_seen_at = now - timedelta(days=10)
    profile.expires_at = short_expiry
    profile.save(update_fields=["last_seen_at", "expires_at"])

    not_found = client.get(reverse("shortener:analytics", args=[foreign.pk]))
    profile.refresh_from_db()
    assert not_found.status_code == 404
    assert profile.expires_at == short_expiry

    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)(link_analytics_url(link))
        assert response.status_code == 405, method

    profile.refresh_from_db()
    assert profile.expires_at == short_expiry
    assert Click.objects.filter(short_url=link).count() == 0


# Guest analytics data and date filters


def test_guest_analytics_scopes_to_selected_link_and_owner(client, monkeypatch):
    freeze_today(monkeypatch)
    profile, selected = create_guest(
        client,
        code="Guest01",
        destination="https://example.com/selected-link",
    )
    add_click_at(selected, local_dt(2026, 12, 23, 10))
    add_click_at(selected, local_dt(2026, 12, 23, 11))
    add_click_at(selected, local_dt(2026, 11, 1, 10))
    other = create_link(
        profile.user,
        code="Guest02",
        destination="https://example.com/other-own-link",
    )
    for hour in range(3):
        add_click_at(other, local_dt(2026, 12, 23, 12 + hour))
    other_guest_client = Client()
    _, foreign = create_guest(
        other_guest_client,
        code="Other01",
        destination="https://example.com/foreign-guest-link",
    )
    for hour in range(5):
        add_click_at(foreign, local_dt(2026, 12, 23, 8 + hour))
    registered = create_user()
    registered_link = create_link(
        registered,
        code="RegLink",
        destination="https://example.com/registered-link",
    )
    for hour in range(7):
        add_click_at(registered_link, local_dt(2026, 12, 23, 2 + hour))

    response = client.get(link_analytics_url(selected, {"range": "7d"}))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["period_total_clicks"] == 2
    assert sum(point["count"] for point in response.context["trend_series"]) == 2
    assert [click.pk for click in response.context["recent_clicks"]] == list(
        selected.clicks.order_by("-clicked_at", "-pk").values_list("pk", flat=True)
    )[:2]
    assert response.context["link"] == selected
    assert metric_value(content, "Clicks in range") == "2"
    assert metric_value(content, "Lifetime clicks") == "3"
    assert metric_value(content, "Peak day") == "Dec 23"
    assert "2 clicks in this day" in content
    assert "https://example.com/selected-link" in content
    assert "https://example.com/other-own-link" not in content
    assert "https://example.com/foreign-guest-link" not in content
    assert "https://example.com/registered-link" not in content
    assert "/OTHER01" not in content
    assert "/REGLINK" not in content


def test_guest_analytics_default_range_is_30_days_and_marks_active_preset(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client)
    add_click_at(link, local_dt(2026, 12, 23, 10))

    response = client.get(link_analytics_url(link))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "30d"
    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert len(response.context["trend_series"]) == 30
    active = re.search(
        rf'<a\b[^>]*href="/links/{link.pk}/analytics/\?range=30d"[^>]*>',
        content,
    )
    assert active is not None
    assert "is-active" in active.group(0)
    assert 'aria-current="true"' in active.group(0)
    assert content.count("dashboard-preset is-active") == 1


@pytest.mark.parametrize(("range_name", "days"), [("7d", 7), ("30d", 30), ("90d", 90)])
def test_guest_analytics_preset_ranges_are_inclusive(client, monkeypatch, range_name, days):
    freeze_today(monkeypatch)
    _, link = create_guest(client)

    response = client.get(link_analytics_url(link, {"range": range_name}))
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == range_name
    assert date_range.start_date == date(2026, 12, 24) - timedelta(days=days - 1)
    assert date_range.end_date == date(2026, 12, 24)
    assert len(response.context["trend_series"]) == days


def test_guest_analytics_valid_custom_range(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client)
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
    assert f'action="/links/{link.pk}/analytics/"' in content
    assert "dashboard-preset is-active" not in content
    assert 'href="/dashboard/' not in content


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
def test_guest_analytics_invalid_filters_fall_back_with_inline_notice(
    client, monkeypatch, params, notice_fragment
):
    freeze_today(monkeypatch)
    _, link = create_guest(client)

    response = client.get(link_analytics_url(link, params))
    content = response.content.decode()
    date_range = response.context["date_range"]

    assert response.status_code == 200
    assert date_range.selected == "30d"
    assert date_range.start_date == date(2026, 11, 25)
    assert date_range.end_date == date(2026, 12, 24)
    assert notice_fragment in date_range.notice
    assert notice_fragment in content
    assert re.search(r'<div\b[^>]*class="dashboard-notice"[^>]*role="alert"[^>]*>', content)
    assert response.context["custom_start"] == ""
    assert response.context["custom_end"] == ""
    assert len(response.context["trend_series"]) == 30


def test_guest_analytics_invalid_filter_input_is_not_echoed(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client)

    response = client.get(
        link_analytics_url(link) + "?start=%3Cscript%3Ealert(1)%3C/script%3E&end=2026-12-10"
    )
    content = response.content.decode()

    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in content
    assert "alert(1)" not in content
    assert response.context["date_range"].selected == "30d"
    assert "YYYY-MM-DD" in content


def test_guest_analytics_all_time_uses_monthly_buckets_and_peak_month(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="Month01")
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


def test_guest_analytics_renders_trend_chart_table_scripts_and_fallback(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="Chart01")
    add_click_at(link, local_dt(2026, 12, 19, 10))
    add_click_at(link, local_dt(2026, 12, 19, 11))
    add_click_at(link, local_dt(2026, 12, 24, 10))

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    content = response.content.decode()
    payload = extract_json_script(content, "click-trend-data")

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
    assert payload == response.context["trend_chart"]
    assert response.context["trend_summary"] == (
        "3 clicks across 7 days, peaking at 2 clicks on Dec 19, 2026."
    )
    assert 'id="click-trend-chart"' in content
    assert 'id="click-trend-summary"' in content
    assert 'role="img"' in content
    assert content.count('role="img"') == 1
    assert "data-chart-container" in content
    assert "data-chart-fallback hidden" in content
    assert "View click trend data table" in content
    assert re.search(
        r'<th scope="row">Dec 19, 2026</th>\s*<td class="text-end">2</td>',
        content,
    )
    assert f'src="{CHARTJS_URL}"' in content
    assert f'integrity="{CHARTJS_SRI}"' in content
    assert 'src="/static/js/dashboard.js"' in content
    assert content.index("chart.umd.min.js") < content.index("/static/js/dashboard.js")
    assert "click-distribution-chart" not in content
    assert "click-distribution-data" not in content
    assert 'href="/dashboard/' not in content


def test_guest_analytics_empty_state_without_clicks_links_back_to_library(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="NoClick")

    response = client.get(link_analytics_url(link))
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
    assert 'href="/links/"' in content
    assert "View your links" in content
    assert 'href="/dashboard/analytics/"' not in content
    assert "View analytics overview" not in content


def test_guest_analytics_empty_state_with_clicks_outside_range(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="OldClic")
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
    assert f'href="/links/{link.pk}/analytics/?range=all"' in content
    assert 'href="/dashboard/' not in content
    assert "View click trend data table" not in content


def test_guest_analytics_recent_clicks_are_latest_ten_newest_first(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="Recent1")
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


def test_guest_analytics_escapes_user_controlled_destination_and_code(client, monkeypatch):
    freeze_today(monkeypatch)
    profile, _ = create_guest(client)
    link = create_link(
        profile.user,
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


def test_guest_analytics_query_count_does_not_grow_with_clicks(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="Query01")
    add_click_at(link, local_dt(2026, 12, 23, 10))
    url = link_analytics_url(link, {"range": "30d"})

    with CaptureQueriesContext(connection) as first_request:
        assert client.get(url).status_code == 200

    for minute in range(1, 15):
        add_click_at(link, local_dt(2026, 12, 23, 10) + timedelta(minutes=minute))

    with CaptureQueriesContext(connection) as second_request:
        assert client.get(url).status_code == 200

    assert len(second_request) == len(first_request)


# Guest library lifetime totals


def test_guest_library_shows_lifetime_totals_scoped_to_guest(client):
    registered = create_user()
    registered_link = create_link(registered, code="Reg1234")
    for _ in range(4):
        registered_link.record_click()
    other_guest_client = Client()
    _, other_guest_link = create_guest(other_guest_client, code="Other01")
    for _ in range(5):
        other_guest_link.record_click()
    profile, own_link = create_guest(client, code="Guest01")
    own_link.record_click()
    own_link.record_click()
    second_link = create_link(profile.user, code="Guest02")
    second_link.record_click()
    raw_token = client.session[GUEST_TOKEN_SESSION_KEY]

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert response.context["total_links"] == 2
    assert response.context["total_clicks"] == 3
    assert metric_value(content, "Total links") == "2"
    assert metric_value(content, "Total clicks") == "3"
    assert 'aria-label="Guest library lifetime totals"' in content
    assert "Short links in this guest session" in content
    assert "Successful redirects, all time" in content
    assert "https://example.com/guest-analytics" in content
    assert "https://example.com/registered" not in content
    assert "Reg1234" not in content
    assert "Other01" not in content
    assert raw_token not in content


def test_guest_library_totals_are_zero_after_deleting_every_link(client):
    _, link = create_guest(client)
    link.record_click()

    response = client.post(reverse("shortener:delete", args=[link.pk]), follow=True)

    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain == [("/links/", 302)]
    assert response.context["total_links"] == 0
    assert response.context["total_clicks"] == 0
    assert metric_value(content, "Total links") == "0"
    assert metric_value(content, "Total clicks") == "0"
    assert "No guest links yet." in content


def test_guest_library_totals_update_after_redirect_click(client):
    _, link = create_guest(client, code="Click01")

    redirect = client.get(reverse("shortener:redirect", args=[link.short_code]))
    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert redirect.status_code == 302
    assert response.status_code == 200
    assert response.context["total_clicks"] == 1
    assert metric_value(content, "Total clicks") == "1"
    assert "1 click" in content


def test_registered_library_does_not_render_guest_total_section(client):
    user = create_user()
    link = create_link(user, code="RegOwn1")
    link.record_click()
    client.force_login(user)

    response = client.get(reverse("shortener:list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert 'aria-label="Guest library lifetime totals"' not in content
    assert "Total links" not in content


# Dashboard separation and preserved click history


def test_dashboard_routes_remain_login_only_for_guest_sessions(client, monkeypatch):
    freeze_today(monkeypatch)
    _, link = create_guest(client, code="Guest01")
    add_click_at(link, local_dt(2026, 12, 23, 10))

    for url in (
        reverse("dashboard:overview"),
        reverse("dashboard:analytics"),
        reverse("dashboard:link-detail", args=[link.pk]),
    ):
        response = client.get(url)
        assert response.status_code == 302
        assert response["Location"] == f"/accounts/login/?next={url}"


def test_click_history_and_analytics_survive_ownership_transfer(client, monkeypatch):
    freeze_today(monkeypatch)
    guest_client = Client()
    _, link = create_guest(guest_client, code="Claim01")
    first = add_click_at(link, local_dt(2026, 12, 23, 10))
    second = add_click_at(link, local_dt(2026, 12, 23, 11))
    user = create_user()

    link.owner = user
    link.save(update_fields=["owner"])
    client.force_login(user)

    response = client.get(link_analytics_url(link, {"range": "7d"}))
    dashboard_response = client.get(reverse("dashboard:link-detail", args=[link.pk]) + "?range=7d")
    content = response.content.decode()

    assert response.status_code == 200
    assert dashboard_response.status_code == 200
    assert dashboard_response.context["period_total_clicks"] == 2
    assert dashboard_response.context["link"].click_count == 2
    assert metric_value(content, "Lifetime clicks") == "2"
    assert metric_value(content, "Clicks in range") == "2"
    assert set(Click.objects.filter(short_url=link).values_list("pk", flat=True)) == {
        first.pk,
        second.pk,
    }
    assert guest_client.get(reverse("shortener:analytics", args=[link.pk])).status_code == 404
