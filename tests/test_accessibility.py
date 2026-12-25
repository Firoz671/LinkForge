"""Accessibility regression tests for LinkForge's rendered pages."""

import re
from html.parser import HTMLParser
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import add_message, constants
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.template.loader import render_to_string
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts.guest import GUEST_TOKEN_SESSION_KEY, create_guest_identity
from apps.shortener.models import ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "Quartz-Meadow-58-Lantern"
DESTINATION = "https://example.com/articles/linkforge?ref=test"
ERROR_TEMPLATES = ("400.html", "403.html", "403_csrf.html", "404.html", "500.html")


class PageAudit(HTMLParser):
    """Collect structural accessibility data from a rendered HTML document."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html_attrs = {}
        self.meta = []
        self.ids = []
        self.elements = []
        self.headings = []
        self.labels_for = set()
        self.buttons = []
        self.tables = []
        self.title = ""
        self._title_parts = []
        self._in_title = False
        self._button_stack = []
        self._table_stack = []
        self._caption_table = None

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        self.elements.append((tag, attr_map))
        if tag == "html":
            self.html_attrs = attr_map
        if tag == "meta":
            self.meta.append(attr_map)
        if attr_map.get("id"):
            self.ids.append(attr_map["id"])
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(tag[1]))
        if tag == "label" and attr_map.get("for"):
            self.labels_for.add(attr_map["for"])
        if tag == "title":
            self._in_title = True
        if tag == "button":
            self._button_stack.append({"attrs": attr_map, "text": []})
        if tag == "table":
            self._table_stack.append({"caption": [], "th_scopes": []})
        if tag == "caption" and self._table_stack:
            self._caption_table = self._table_stack[-1]
        if tag == "th" and self._table_stack:
            self._table_stack[-1]["th_scopes"].append(attr_map.get("scope"))

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)
        if self._button_stack:
            self._button_stack[-1]["text"].append(data)
        if self._caption_table is not None:
            self._caption_table["caption"].append(data)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
            self.title = " ".join("".join(self._title_parts).split())
        if tag == "button" and self._button_stack:
            button = self._button_stack.pop()
            text = " ".join("".join(button["text"]).split())
            self.buttons.append({"attrs": button["attrs"], "text": text})
        if tag == "caption":
            self._caption_table = None
        if tag == "table" and self._table_stack:
            table = self._table_stack.pop()
            table["caption"] = " ".join("".join(table["caption"]).split())
            self.tables.append(table)


def audit(content):
    page = PageAudit()
    page.feed(content)
    page.close()
    return page


def create_user(username="alice"):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password=PASSWORD,
    )


def create_link(owner, *, code="Ab12Cd9", destination=DESTINATION):
    return ShortURL.objects.create(
        owner=owner,
        destination_url=destination,
        short_code=code,
    )


@pytest.fixture
def rendered_pages(client):
    """Render every main public, authenticated, and error page once."""
    pages = {}
    anonymous = Client()

    for name, url in {
        "home": reverse("home"),
        "login": reverse("accounts:login"),
        "register": reverse("accounts:register"),
    }.items():
        response = anonymous.get(url)
        assert response.status_code == 200
        pages[name] = response.content.decode()

    response = anonymous.get("/missing-accessibility-audit-page/")
    assert response.status_code == 404
    pages["not_found"] = response.content.decode()

    for template_name in ERROR_TEMPLATES:
        pages[template_name] = render_to_string(template_name)

    guest_client = Client()
    with patch("apps.shortener.models.generate_short_code", return_value="GuestA1"):
        response = guest_client.post(
            reverse("shortener:create"),
            {"destination_url": DESTINATION},
        )
    assert response.status_code == 302
    guest_link = ShortURL.objects.get(short_code="GuestA1")
    guest_link.record_click()
    for name, url in {
        "guest_links": reverse("shortener:list"),
        "guest_link_analytics": reverse("shortener:analytics", args=[guest_link.pk]),
    }.items():
        response = guest_client.get(url)
        assert response.status_code == 200
        pages[name] = response.content.decode()

    user = create_user()
    link = create_link(user)
    link.record_click()
    client.force_login(user)

    authenticated = {
        "profile": reverse("accounts:profile"),
        "links": reverse("shortener:list"),
        "link_create": reverse("shortener:create"),
        "link_edit": reverse("shortener:edit", args=[link.pk]),
        "link_delete": reverse("shortener:delete", args=[link.pk]),
        "dashboard": reverse("dashboard:overview"),
        "analytics": reverse("dashboard:analytics"),
        "link_analytics": reverse("dashboard:link-detail", args=[link.pk]),
    }
    for name, url in authenticated.items():
        response = client.get(url)
        assert response.status_code == 200
        pages[name] = response.content.decode()

    claim_client = Client()
    claim_profile, claim_token = create_guest_identity()
    claim_link = ShortURL.objects.create(
        owner=claim_profile.user,
        destination_url=DESTINATION,
        short_code="ClaimA1",
    )
    claim_link.record_click()
    claim_client.force_login(user)
    claim_session = claim_client.session
    claim_session[GUEST_TOKEN_SESSION_KEY] = claim_token
    claim_session.save()
    response = claim_client.get(reverse("accounts:claim"))
    assert response.status_code == 200
    pages["claim"] = response.content.decode()

    return pages


# Document shell and landmarks


def test_pages_have_accessible_document_shell_and_landmarks(rendered_pages):
    for name, content in rendered_pages.items():
        page = audit(content)

        assert page.html_attrs.get("lang") == "en", name
        assert page.title, name
        viewport = [meta for meta in page.meta if meta.get("name") == "viewport"]
        assert viewport and "width=device-width" in viewport[0].get("content", ""), name
        description = [meta for meta in page.meta if meta.get("name") == "description"]
        assert description and description[0].get("content"), name

        skip_links = [
            attrs
            for tag, attrs in page.elements
            if tag == "a" and "skip-link" in attrs.get("class", "").split()
        ]
        assert len(skip_links) == 1, name
        assert skip_links[0].get("href") == "#main-content", name
        assert "Skip to main content" in content, name

        mains = [attrs for tag, attrs in page.elements if tag == "main"]
        assert len(mains) == 1, name
        assert mains[0].get("id") == "main-content", name

        primary_navs = [
            attrs
            for tag, attrs in page.elements
            if tag == "nav" and attrs.get("aria-label") == "Primary navigation"
        ]
        assert len(primary_navs) == 1, name


def test_pages_have_unique_ids_and_resolve_aria_and_fragment_references(rendered_pages):
    for name, content in rendered_pages.items():
        page = audit(content)
        duplicates = sorted({id_ for id_ in page.ids if page.ids.count(id_) > 1})
        assert not duplicates, f"{name}: duplicate ids {duplicates}"

        ids = set(page.ids)
        for tag, attrs in page.elements:
            for attribute in ("aria-describedby", "aria-labelledby", "aria-controls"):
                for token in (attrs.get(attribute) or "").split():
                    assert token in ids, f"{name}: unresolved {attribute}={token!r} on <{tag}>"
            href = attrs.get("href") or ""
            if href.startswith("#") and len(href) > 1:
                assert href[1:] in ids, f"{name}: unresolved fragment {href!r} on <{tag}>"


def test_pages_have_one_h1_and_no_skipped_heading_levels(rendered_pages):
    for name, content in rendered_pages.items():
        headings = audit(content).headings
        assert headings.count(1) == 1, f"{name}: headings {headings}"
        assert headings[0] == 1, f"{name}: first heading is {headings[0]}"
        for previous, current in zip(headings, headings[1:], strict=False):
            assert current <= previous + 1, f"{name}: skipped heading level in {headings}"


def test_rendered_form_controls_and_buttons_have_accessible_names(rendered_pages):
    for name, content in rendered_pages.items():
        page = audit(content)
        ids = set(page.ids)

        for tag, attrs in page.elements:
            if tag not in {"input", "select", "textarea"}:
                continue
            input_type = attrs.get("type", "text").lower()
            if tag == "input" and input_type in {
                "hidden",
                "submit",
                "reset",
                "button",
                "image",
            }:
                continue
            control_id = attrs.get("id")
            has_label = bool(control_id and control_id in page.labels_for)
            described_by = (attrs.get("aria-labelledby") or "").split()
            has_aria_name = bool(attrs.get("aria-label")) or any(
                token in ids for token in described_by
            )
            assert has_label or has_aria_name, f"{name}: unlabeled <{tag}> {attrs}"

        for button in page.buttons:
            attrs = button["attrs"]
            has_aria_name = bool(attrs.get("aria-label") or attrs.get("aria-labelledby"))
            assert has_aria_name or button["text"], f"{name}: unnamed button {attrs}"


def test_password_toggles_are_named_and_control_password_inputs(client):
    cases = (
        (reverse("accounts:login"), 1),
        (reverse("accounts:register"), 2),
    )
    for url, expected_count in cases:
        content = client.get(url).content.decode()
        page = audit(content)
        toggles = [
            attrs
            for tag, attrs in page.elements
            if tag == "button" and "data-password-toggle" in attrs
        ]

        assert len(toggles) == expected_count, url
        assert content.count("data-password-field") == expected_count, url
        for attrs in toggles:
            target = attrs["data-password-toggle"]
            assert attrs.get("type") == "button"
            assert attrs.get("aria-controls") == target
            assert attrs.get("aria-pressed") == "false"
            assert attrs.get("aria-label", "").startswith("Show ")
            targets = [
                input_attrs
                for tag, input_attrs in page.elements
                if tag == "input" and input_attrs.get("id") == target
            ]
            assert len(targets) == 1
            assert targets[0].get("type") == "password"


# Form error association and validation feedback


def test_clean_login_form_has_no_error_summary_or_invalid_state(client):
    content = client.get(reverse("accounts:login")).content.decode()
    page = audit(content)

    assert "error-summary" not in page.ids
    assert not [attrs for _, attrs in page.elements if "data-error-summary" in attrs]
    assert not [attrs for _, attrs in page.elements if attrs.get("role") == "alert"]
    assert "aria-invalid" not in content
    assert "is-invalid" not in content


def test_invalid_login_renders_one_focusable_error_summary_with_field_links(client):
    response = client.post(reverse("accounts:login"), {"username": "", "password": ""})
    content = response.content.decode()
    page = audit(content)

    assert response.status_code == 200
    summaries = [attrs for _, attrs in page.elements if "data-error-summary" in attrs]
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.get("id") == "error-summary"
    assert summary.get("role") == "alert"
    assert summary.get("tabindex") == "-1"
    assert "form-error-summary" in summary.get("class", "").split()
    assert "Please fix the errors below." in content

    links = [
        attrs["href"]
        for tag, attrs in page.elements
        if tag == "a" and (attrs.get("href") or "").startswith("#id_")
    ]
    assert set(links) == {"#id_username", "#id_password"}
    ids = set(page.ids)
    for href in links:
        assert href[1:] in ids

    alert_elements = [attrs for _, attrs in page.elements if attrs.get("role") == "alert"]
    assert len(alert_elements) == 1


def test_invalid_login_fields_expose_aria_invalid_and_error_descriptions(client):
    response = client.post(reverse("accounts:login"), {"username": "", "password": ""})
    content = response.content.decode()
    page = audit(content)
    ids = set(page.ids)

    for field_name in ("username", "password"):
        inputs = [
            attrs
            for tag, attrs in page.elements
            if tag == "input" and attrs.get("name") == field_name
        ]
        assert len(inputs) == 1
        attrs = inputs[0]
        assert attrs.get("aria-invalid") == "true"
        assert "is-invalid" in attrs.get("class", "").split()

        error_id = f"id_{field_name}_error"
        assert error_id in attrs.get("aria-describedby", "").split()
        assert error_id in ids
        errors = [a for _, a in page.elements if a.get("id") == error_id]
        assert len(errors) == 1
        assert "role" not in errors[0]


def test_failed_login_summary_omits_password_and_escapes_username(client):
    marker = "S3cret-Marker-99"
    submitted_username = "<script>alert('x')</script>"

    response = client.post(
        reverse("accounts:login"),
        {"username": submitted_username, "password": marker},
    )
    content = response.content.decode()
    page = audit(content)

    assert response.status_code == 200
    assert marker not in content
    assert submitted_username not in content
    assert "&lt;script&gt;" in content
    assert "Please enter a correct username and password." in content

    alerts = [attrs for _, attrs in page.elements if attrs.get("role") == "alert"]
    assert len(alerts) == 1
    assert alerts[0].get("id") == "error-summary"
    assert not [
        attrs
        for tag, attrs in page.elements
        if tag == "a" and (attrs.get("href") or "").startswith("#id_")
    ]
    assert "aria-invalid" not in content


def test_register_renders_help_text_and_links_it_to_fields(client):
    content = client.get(reverse("accounts:register")).content.decode()
    page = audit(content)

    expected_help_ids = {
        "username": "id_username_helptext",
        "password1": "id_password1_helptext",
        "password2": "id_password2_helptext",
    }
    for field_name, help_id in expected_help_ids.items():
        inputs = [
            attrs
            for tag, attrs in page.elements
            if tag == "input" and attrs.get("name") == field_name
        ]
        assert len(inputs) == 1
        assert help_id in inputs[0].get("aria-describedby", "").split()

        help_elements = [attrs for _, attrs in page.elements if attrs.get("id") == help_id]
        assert len(help_elements) == 1
        match = re.search(rf'<div id="{help_id}"[^>]*>(.*?)</div>', content, re.S)
        assert match, help_id
        help_text = re.sub(r"<[^>]+>", " ", match.group(1))
        assert help_text.strip(), help_id

    email_inputs = [
        attrs for tag, attrs in page.elements if tag == "input" and attrs.get("name") == "email"
    ]
    assert len(email_inputs) == 1
    assert not email_inputs[0].get("aria-describedby")


def test_invalid_register_associates_help_text_and_errors_with_each_field(client):
    create_user(username="newuser")

    response = client.post(
        reverse("accounts:register"),
        {
            "username": "newuser",
            "email": "not-an-email",
            "password1": "short",
            "password2": "different",
        },
    )
    content = response.content.decode()
    page = audit(content)
    ids = set(page.ids)

    assert response.status_code == 200
    invalid_fields = ("username", "email", "password2")
    for field_name in invalid_fields:
        inputs = [
            attrs
            for tag, attrs in page.elements
            if tag == "input" and attrs.get("name") == field_name
        ]
        assert len(inputs) == 1, field_name
        attrs = inputs[0]
        assert attrs.get("aria-invalid") == "true", field_name
        assert "is-invalid" in attrs.get("class", "").split()

        described = attrs.get("aria-describedby", "").split()
        error_id = f"id_{field_name}_error"
        assert error_id in described
        assert error_id in ids
        errors = [a for _, a in page.elements if a.get("id") == error_id]
        assert len(errors) == 1
        assert "role" not in errors[0]

    for field_name, help_id in (
        ("username", "id_username_helptext"),
        ("password2", "id_password2_helptext"),
    ):
        attrs = [
            input_attrs
            for tag, input_attrs in page.elements
            if tag == "input" and input_attrs.get("name") == field_name
        ][0]
        assert help_id in attrs.get("aria-describedby", "").split()

    password1_input = [
        attrs for tag, attrs in page.elements if tag == "input" and attrs.get("name") == "password1"
    ][0]
    assert "aria-invalid" not in password1_input
    assert "id_password1_helptext" in password1_input.get("aria-describedby", "").split()

    summary_links = {
        attrs["href"]
        for tag, attrs in page.elements
        if tag == "a" and (attrs.get("href") or "").startswith("#id_")
    }
    assert {"#id_username", "#id_email", "#id_password2"} <= summary_links
    for href in summary_links:
        assert href[1:] in ids

    summaries = [attrs for _, attrs in page.elements if "data-error-summary" in attrs]
    assert len(summaries) == 1
    alerts = [attrs for _, attrs in page.elements if attrs.get("role") == "alert"]
    assert len(alerts) == 1


def test_register_error_summary_omits_submitted_passwords(client):
    password_one = "Strong-Marker-One-58!"
    password_two = "Strong-Marker-Two-58!"

    response = client.post(
        reverse("accounts:register"),
        {
            "username": "newuser",
            "email": "new@example.com",
            "password1": password_one,
            "password2": password_two,
        },
    )
    content = response.content.decode()
    page = audit(content)

    assert response.status_code == 200
    assert password_one not in content
    assert password_two not in content

    summary_links = {
        attrs["href"]
        for tag, attrs in page.elements
        if tag == "a" and (attrs.get("href") or "").startswith("#id_")
    }
    assert "#id_password2" in summary_links
    error_match = re.search(r'<div id="id_password2_error"[^>]*>(.*?)</div>', content, re.S)
    assert error_match
    assert "match" in error_match.group(1).lower()
    assert len([attrs for _, attrs in page.elements if attrs.get("role") == "alert"]) == 1


@pytest.mark.parametrize("mode", ["create", "edit"])
def test_invalid_link_form_links_error_and_help_text_to_destination_field(client, mode):
    user = create_user()
    client.force_login(user)

    if mode == "create":
        url = reverse("shortener:create")
        stored_link = None
    else:
        stored_link = create_link(user, destination="https://example.com/keep-this")
        url = reverse("shortener:edit", args=[stored_link.pk])

    response = client.post(url, {"destination_url": "ftp://example.com/file"})
    content = response.content.decode()
    page = audit(content)
    ids = set(page.ids)

    assert response.status_code == 200
    inputs = [
        attrs
        for tag, attrs in page.elements
        if tag == "input" and attrs.get("name") == "destination_url"
    ]
    assert len(inputs) == 1
    attrs = inputs[0]
    assert attrs.get("aria-invalid") == "true"
    assert "is-invalid" in attrs.get("class", "").split()

    described = attrs.get("aria-describedby", "").split()
    assert "id_destination_url_helptext" in described
    assert "id_destination_url_error" in described
    assert {"id_destination_url_helptext", "id_destination_url_error"} <= ids

    errors = [
        error_attrs
        for _, error_attrs in page.elements
        if error_attrs.get("id") == "id_destination_url_error"
    ]
    assert len(errors) == 1
    assert "role" not in errors[0]

    summaries = [summary for _, summary in page.elements if "data-error-summary" in summary]
    assert len(summaries) == 1
    summary_links = [
        link_attrs["href"]
        for tag, link_attrs in page.elements
        if tag == "a" and (link_attrs.get("href") or "").startswith("#id_")
    ]
    assert summary_links == ["#id_destination_url"]
    assert len([a for _, a in page.elements if a.get("role") == "alert"]) == 1

    if stored_link is not None:
        stored_link.refresh_from_db()
        assert stored_link.destination_url == "https://example.com/keep-this"


def test_clean_link_forms_omit_error_summary_and_link_help_text(client):
    user = create_user()
    link = create_link(user)
    client.force_login(user)

    for url in (
        reverse("shortener:create"),
        reverse("shortener:edit", args=[link.pk]),
    ):
        content = client.get(url).content.decode()
        page = audit(content)
        assert not [attrs for _, attrs in page.elements if "data-error-summary" in attrs]

        inputs = [
            attrs
            for tag, attrs in page.elements
            if tag == "input" and attrs.get("name") == "destination_url"
        ]
        assert len(inputs) == 1
        attrs = inputs[0]
        assert "aria-invalid" not in attrs
        assert "is-invalid" not in attrs.get("class", "").split()
        assert attrs.get("aria-describedby", "").split() == ["id_destination_url_helptext"]
        assert any(a.get("id") == "id_destination_url_helptext" for _, a in page.elements)


# Live regions and feedback


def test_success_flash_messages_use_status_role_and_labeled_dismiss_button(client):
    create_user()

    response = client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": PASSWORD},
        follow=True,
    )
    content = response.content.decode()
    page = audit(content)

    assert response.status_code == 200
    assert "Welcome back, alice!" in content

    wrappers = [
        attrs for _, attrs in page.elements if "flash-messages" in attrs.get("class", "").split()
    ]
    assert len(wrappers) == 1
    assert "aria-live" not in wrappers[0]

    alerts = [
        attrs
        for _, attrs in page.elements
        if {"alert", "alert-success"} <= set(attrs.get("class", "").split())
    ]
    assert len(alerts) == 1
    assert alerts[0].get("role") == "status"
    assert alerts[0].get("aria-atomic") == "true"

    dismiss_buttons = [
        attrs
        for tag, attrs in page.elements
        if tag == "button" and attrs.get("data-bs-dismiss") == "alert"
    ]
    assert len(dismiss_buttons) == 1
    assert dismiss_buttons[0].get("aria-label") == "Dismiss notification"

    assert not [attrs for _, attrs in page.elements if attrs.get("role") == "alert"]
    live_regions = [attrs for _, attrs in page.elements if "aria-live" in attrs]
    assert len(live_regions) == 1
    assert live_regions[0].get("id") == "status-announcer"


def test_error_flash_messages_use_alert_role_without_nested_live_region():
    request = RequestFactory().get("/")
    request.session = SessionStore()
    request._messages = FallbackStorage(request)
    add_message(request, constants.ERROR, "Danger marker message")

    content = render_to_string("base.html", request=request)
    page = audit(content)

    assert "Danger marker message" in content
    wrappers = [
        attrs for _, attrs in page.elements if "flash-messages" in attrs.get("class", "").split()
    ]
    assert len(wrappers) == 1
    assert "aria-live" not in wrappers[0]

    alerts = [
        attrs
        for _, attrs in page.elements
        if {"alert", "alert-danger"} <= set(attrs.get("class", "").split())
    ]
    assert len(alerts) == 1
    assert alerts[0].get("role") == "alert"
    assert alerts[0].get("aria-atomic") == "true"

    dismiss_buttons = [
        attrs
        for tag, attrs in page.elements
        if tag == "button" and attrs.get("data-bs-dismiss") == "alert"
    ]
    assert len(dismiss_buttons) == 1
    assert dismiss_buttons[0].get("aria-label") == "Dismiss notification"


def test_every_page_has_a_single_polite_visually_hidden_status_announcer(
    rendered_pages,
):
    for name, content in rendered_pages.items():
        page = audit(content)
        announcers = [attrs for _, attrs in page.elements if "data-status-announcer" in attrs]
        assert len(announcers) == 1, name
        attrs = announcers[0]
        assert attrs.get("id") == "status-announcer", name
        assert attrs.get("role") == "status", name
        assert attrs.get("aria-live") == "polite", name
        assert attrs.get("aria-atomic") == "true", name
        assert "visually-hidden" in attrs.get("class", "").split(), name
        assert re.search(r"<div[^>]*data-status-announcer[^>]*></div>", content), name

        live_regions = [a for _, a in page.elements if "aria-live" in a]
        assert len(live_regions) == 1, name


# Charts, tables, and decorative icons


def test_chart_canvases_have_accessible_names_and_summary_descriptions(rendered_pages):
    for name, expected_count in (("analytics", 2), ("link_analytics", 1)):
        content = rendered_pages[name]
        page = audit(content)
        canvases = [attrs for tag, attrs in page.elements if tag == "canvas"]
        assert len(canvases) == expected_count, name

        for attrs in canvases:
            assert attrs.get("role") == "img", name
            assert attrs.get("aria-label"), name
            described_by = attrs.get("aria-describedby", "").split()
            assert described_by, name
            for target in described_by:
                match = re.search(rf'id="{re.escape(target)}"[^>]*>(.*?)</p>', content, re.S)
                assert match, f"{name}: missing described-by target {target}"
                summary = re.sub(r"<[^>]+>", "", match.group(1)).strip()
                assert summary, f"{name}: empty description {target}"


def test_dashboard_tables_expose_captions_and_scoped_headers(rendered_pages):
    for name, minimum_tables in (("analytics", 3), ("link_analytics", 2)):
        tables = audit(rendered_pages[name]).tables
        assert len(tables) >= minimum_tables, name
        for table in tables:
            assert table["caption"], f"{name}: table missing caption"
            assert all(scope in {"col", "row"} for scope in table["th_scopes"]), (
                f"{name}: unscoped header in {table['th_scopes']}"
            )
            assert "col" in table["th_scopes"], name
            assert "row" in table["th_scopes"], name


def test_all_inline_svg_icons_are_hidden_from_assistive_technology(rendered_pages):
    for name, content in rendered_pages.items():
        page = audit(content)
        svgs = [attrs for tag, attrs in page.elements if tag == "svg"]
        assert svgs, name
        for attrs in svgs:
            assert attrs.get("aria-hidden") == "true", f"{name}: exposed svg {attrs}"
