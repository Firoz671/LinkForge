"""UI, accessibility-style, and workflow regression tests for LinkForge."""

import re
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.accounts.forms import LoginForm
from apps.shortener.forms import ShortURLForm
from apps.shortener.models import ShortURL

pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "Quartz-Meadow-58-Lantern"
DESTINATION = "https://example.com/articles/linkforge?ref=test"


def read_static(relative_path):
    path = finders.find(relative_path)
    assert path is not None, relative_path
    return Path(path).read_text(encoding="utf-8")


def read_css():
    return read_static("css/style.css")


def read_js():
    return read_static("js/main.js")


def css_block(css, selector):
    match = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match, f"missing CSS rule for {selector}"
    return match.group(1)


def grouped_css_block(css, selector):
    match = re.search(re.escape(selector) + r"[^{}]*\{([^}]*)\}", css, re.S)
    assert match, f"missing grouped CSS rule for {selector}"
    return match.group(1)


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


# Focus, contrast, and typography regressions


def test_global_focus_visible_outline_is_solid_brand_color():
    css = read_css()

    assert re.search(
        r"\n:focus-visible\s*\{\s*outline:\s*3px solid var\(--lf-indigo-600\);\s*"
        r"outline-offset:\s*3px;\s*\}",
        css,
    )
    assert "rgba(79, 70, 229, 0.45)" not in css


def test_interactive_controls_have_high_specificity_focus_outlines():
    css = read_css()
    match = re.search(
        r"\.btn:focus-visible,.*?\.navbar-toggler:focus-visible\s*\{([^}]*)\}",
        css,
        re.S,
    )
    assert match
    selectors = match.group(0)
    for selector in (
        ".btn:focus-visible",
        ".btn-close:focus-visible",
        ".form-check-input:focus-visible",
        ".form-control:focus-visible",
        ".form-select:focus-visible",
        ".nav-link:focus-visible",
        ".navbar-brand:focus-visible",
        ".navbar-toggler:focus-visible",
    ):
        assert selector in selectors
    assert "outline: 3px solid var(--lf-indigo-600);" in match.group(1)
    assert "outline-offset: 3px;" in match.group(1)


def test_cta_and_danger_focus_outlines_override_brand_color():
    css = read_css()

    assert "outline-color: var(--lf-white);" in css_block(css, ".cta-panel :focus-visible")
    assert "outline-color: #991b1b;" in css_block(css, ".btn-danger:focus-visible")


def test_form_controls_have_strong_focus_and_invalid_states():
    css = read_css()

    auth_focus = css_block(css, ".auth-field .form-control:focus")
    assert "border-color: var(--lf-indigo-600);" in auth_focus
    assert "rgba(79, 70, 229, 0.28)" in auth_focus

    auth_focus_visible = css_block(css, ".auth-field .form-control:focus-visible")
    assert "outline: 3px solid var(--lf-indigo-600);" in auth_focus_visible
    assert "outline-offset: 2px;" in auth_focus_visible

    invalid = css_block(css, ".auth-field .form-control.is-invalid")
    assert "border-color: #b42318;" in invalid

    invalid_focus = css_block(css, ".auth-field .form-control.is-invalid:focus")
    assert "border-color: #b42318;" in invalid_focus
    assert "rgba(180, 35, 24, 0.28)" in invalid_focus

    invalid_focus_visible = css_block(css, ".auth-field .form-control.is-invalid:focus-visible")
    assert "outline-color: #b42318;" in invalid_focus_visible

    range_focus = css_block(css, ".dashboard-custom-range .form-control:focus")
    assert "border-color: var(--lf-indigo-600);" in range_focus
    assert "rgba(79, 70, 229, 0.28)" in range_focus

    range_focus_visible = css_block(css, ".dashboard-custom-range .form-control:focus-visible")
    assert "outline: 3px solid var(--lf-indigo-600);" in range_focus_visible
    assert "outline-offset: 2px;" in range_focus_visible

    assert "#dc3545" not in css


def test_css_typography_never_drops_below_075rem():
    css = read_css()

    sizes = [float(size) for size in re.findall(r"font-size:\s*([0-9.]+)rem", css)]
    assert sizes
    assert min(sizes) >= 0.75, f"smallest font-size is {min(sizes)}rem"

    for selector in (
        ".preview-label",
        ".preview-block__label",
        ".preview-url__tag",
        ".preview-metric small",
        ".floating-chip small",
        ".status-pill",
        ".link-card__label",
        ".dashboard-table thead th",
        ".dashboard-recent-item__meta dt",
    ):
        match = re.search(
            re.escape(selector) + r"[^{}]*\{[^}]*font-size:\s*([0-9.]+)rem",
            css,
            re.S,
        )
        assert match, f"missing font-size for {selector}"
        assert float(match.group(1)) >= 0.75, selector


def test_form_placeholder_and_cta_text_colors_improve_contrast():
    css = read_css()

    placeholder = css_block(css, ".auth-field .form-control::placeholder")
    assert "color: var(--lf-slate-500);" in placeholder

    eyebrow = css_block(css, ".section-eyebrow--light")
    assert "color: var(--lf-indigo-100);" in eyebrow

    cta_note = css_block(css, ".cta-note")
    assert "color: rgba(255, 255, 255, 0.88);" in cta_note
    assert "font-size: 0.86rem;" in cta_note


def test_secondary_link_labels_use_darker_slate_for_contrast():
    css = read_css()

    for selector in (".link-card__label", ".link-card__meta"):
        assert "color: var(--lf-slate-600);" in css_block(css, selector)


def test_prefers_reduced_motion_disables_pending_spinner():
    css = read_css()
    _, _, reduced_motion = css.partition("@media (prefers-reduced-motion: reduce)")

    assert reduced_motion
    assert re.search(
        r"\.btn\.is-pending::before\s*\{\s*animation:\s*none;\s*\}",
        reduced_motion,
    )


def test_pending_button_styles_define_spinner_and_icon_swap():
    css = read_css()

    pending = css_block(css, ".btn.is-pending")
    assert "display: inline-flex;" in pending
    assert "cursor: progress;" in pending
    assert "pointer-events: none;" in pending

    assert "opacity: 1;" in css_block(css, ".btn.is-pending:disabled")
    assert "display: none;" in css_block(css, ".btn.is-pending > .icon")

    spinner = css_block(css, ".btn.is-pending::before")
    for declaration in (
        'content: "";',
        "width: 1rem;",
        "height: 1rem;",
        "border: 2px solid currentColor;",
        "border-right-color: transparent;",
        "border-radius: 50%;",
        "animation: spin 0.7s linear infinite;",
    ):
        assert declaration in spinner
    assert re.search(
        r"@keyframes spin\s*\{\s*to\s*\{\s*transform:\s*rotate\(360deg\);\s*\}\s*\}",
        css,
    )


def test_visually_hidden_utility_uses_standard_clipping_technique():
    css = read_css()
    block = css_block(css, ".visually-hidden")

    for declaration in (
        "position: absolute !important;",
        "width: 1px !important;",
        "height: 1px !important;",
        "overflow: hidden !important;",
        "clip: rect(0, 0, 0, 0) !important;",
        "white-space: nowrap !important;",
    ):
        assert declaration in block


def test_copy_feedback_states_have_visible_success_and_failure_styles():
    css = read_css()

    copied = grouped_css_block(css, ".link-card__action.is-copied")
    assert "background-color: #f0fdf4;" in copied
    assert "color: #166534;" in copied

    error = grouped_css_block(css, ".link-card__action.is-copy-error")
    assert "border-color: #fecaca;" in error
    assert "background-color: #fef2f2;" in error
    assert "color: #b42318;" in error


# JavaScript interaction regressions


def test_main_js_focuses_error_summary_for_keyboard_and_screen_reader_users():
    js = read_js()

    assert 'document.querySelector("[data-error-summary]")' in js
    assert re.search(r"if \(errorSummary\) \{\s*errorSummary\.focus\(\);", js)


def test_main_js_copy_failure_provides_visible_and_announced_feedback():
    js = read_js()

    assert 'button.classList.toggle("is-copy-error", !copied)' in js
    assert 'label.textContent = copied ? "Copied" : "Copy failed";' in js
    assert "`Copy failed for ${copySubject}. Try again`" in js
    assert "`Could not copy ${copySubject}. Try again or select the link manually.`" in js
    assert "announceStatus(" in js
    assert 'button.setAttribute("aria-label", originalAriaLabel)' in js
    assert "if (!copied)" not in js


def test_main_js_copy_fallback_restores_focus_to_previously_focused_element():
    js = read_js()

    assert "const previouslyFocused = document.activeElement;" in js
    assert "document.contains(previouslyFocused)" in js
    assert "previouslyFocused.focus({ preventScroll: true });" in js


def test_main_js_prevents_double_submission_and_resets_on_pageshow():
    js = read_js()

    assert "if (submitting) {" in js
    assert "event.preventDefault();" in js
    assert "button.disabled = true;" in js
    assert "button.disabled = false;" in js
    assert 'form.setAttribute("aria-busy", "true")' in js
    assert 'form.removeAttribute("aria-busy")' in js
    assert 'button.classList.add("is-pending")' in js
    assert 'button.classList.remove("is-pending")' in js
    assert 'button.getAttribute("data-pending-label")' in js
    assert 'button.querySelector("[data-submit-label]")' in js
    assert "announceStatus(pendingMessage);" in js
    assert 'window.addEventListener("pageshow", () => {' in js
    assert "resetSubmitState();" in js


# Submit and copy markup contracts


def test_submit_buttons_expose_pending_labels_while_preserving_visible_text(client):
    user = create_user()
    link = create_link(user)

    anonymous = client.__class__()
    pages = [
        ("login", anonymous.get(reverse("accounts:login")).content.decode()),
        ("register", anonymous.get(reverse("accounts:register")).content.decode()),
    ]
    client.force_login(user)
    pages.extend(
        [
            ("create", client.get(reverse("shortener:create")).content.decode()),
            (
                "edit",
                client.get(reverse("shortener:edit", args=[link.pk])).content.decode(),
            ),
            (
                "delete",
                client.get(reverse("shortener:delete", args=[link.pk])).content.decode(),
            ),
            ("analytics", client.get(reverse("dashboard:analytics")).content.decode()),
        ]
    )

    expected = {
        "login": [("Logging in...", "Login")],
        "register": [("Creating account...", "Create account")],
        "create": [
            ("Logging out...", "Logout"),
            ("Creating short link...", "Create short link"),
        ],
        "edit": [("Logging out...", "Logout"), ("Saving...", "Save destination")],
        "delete": [("Logging out...", "Logout"), ("Deleting...", "Delete short link")],
        "analytics": [("Logging out...", "Logout"), ("Applying...", "Apply custom range")],
    }

    for page_name, content in pages:
        pairs = []
        matches = re.findall(
            r'<button\b[^>]*data-pending-label="([^"]+)"[^>]*>(.*?)</button>',
            content,
            re.S,
        )
        for pending_label, inner in matches:
            label_match = re.search(r"<span data-submit-label>(.*?)</span>", inner, re.S)
            assert label_match, page_name
            pairs.append((pending_label, label_match.group(1).strip()))
        assert pairs == expected[page_name], page_name


def test_copy_buttons_have_stable_accessible_names_and_unique_payloads(client):
    user = create_user()
    create_link(user, code="Ab12Cd9", destination="https://example.com/one")
    create_link(user, code="Zz98Yy7", destination="https://example.com/two")
    client.force_login(user)

    content = client.get(reverse("shortener:list")).content.decode()
    matches = re.findall(
        r"(<button\b(?=[^>]*link-card__copy)[^>]*>)(.*?)</button>",
        content,
        re.S,
    )
    assert len(matches) == 2

    collected = {}
    for opening_tag, inner in matches:
        aria_label = re.search(r'aria-label="([^"]+)"', opening_tag)
        copy_text = re.search(r'data-copy-text="([^"]+)"', opening_tag)
        assert aria_label and copy_text
        assert 'type="button"' in opening_tag
        assert "aria-live" not in opening_tag and "aria-live" not in inner

        visible_label = re.search(r"<span data-copy-label>([^<]+)</span>", inner)
        assert visible_label and visible_label.group(1).strip() == "Copy"
        assert "icon-copy" in inner
        collected[aria_label.group(1)] = copy_text.group(1)

    assert collected == {
        "Copy short link /Ab12Cd9": "http://testserver/Ab12Cd9",
        "Copy short link /Zz98Yy7": "http://testserver/Zz98Yy7",
    }


# Auth round trips and view method limits


@pytest.mark.parametrize("route_name", ["links", "analytics", "link_analytics", "link_edit"])
def test_protected_route_login_round_trip_preserves_next_destination(client, route_name):
    user = create_user()
    link = create_link(user)
    target = {
        "links": reverse("shortener:list"),
        "analytics": reverse("dashboard:analytics"),
        "link_analytics": reverse("dashboard:link-detail", args=[link.pk]),
        "link_edit": reverse("shortener:edit", args=[link.pk]),
    }[route_name]

    protected = client.get(target)
    assert protected.status_code == 302
    login_url = protected["Location"]
    assert login_url == f"/accounts/login/?next={target}"

    login_page = client.get(login_url)
    assert f'name="next" value="{target}"' in login_page.content.decode()

    logged_in = client.post(
        login_url,
        {"username": "alice", "password": PASSWORD, "next": target},
    )
    assert logged_in.status_code == 302
    assert logged_in["Location"] == target
    assert client.get(target).status_code == 200


def test_create_view_rejects_unsupported_patch_and_delete_methods(client):
    user = create_user()
    client.force_login(user)
    url = reverse("shortener:create")

    for method in ("patch", "delete"):
        response = getattr(client, method)(
            url, data={"destination_url": "https://example.com/blocked"}
        )
        assert response.status_code == 405, method

    assert ShortURL.objects.filter(owner=user).count() == 0


def test_edit_view_rejects_unsupported_patch_and_delete_methods(client):
    user = create_user()
    link = create_link(user, destination="https://example.com/original")
    client.force_login(user)
    url = reverse("shortener:edit", args=[link.pk])

    for method in ("patch", "delete"):
        response = getattr(client, method)(
            url, data={"destination_url": "https://example.com/changed"}
        )
        assert response.status_code == 405, method

    link.refresh_from_db()
    assert link.destination_url == "https://example.com/original"
    assert ShortURL.objects.filter(pk=link.pk).exists()


def test_list_view_rejects_unsafe_http_methods(client):
    user = create_user()
    client.force_login(user)
    url = reverse("shortener:list")

    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)(url)
        assert response.status_code == 405, method


# Query count and shared partial regressions


def test_link_list_query_count_does_not_grow_with_link_count(client):
    user = create_user()
    create_link(user, code="One0001")
    client.force_login(user)
    url = reverse("shortener:list")

    with CaptureQueriesContext(connection) as first_request:
        assert client.get(url).status_code == 200

    for index in range(5):
        create_link(user, code=f"Extra{index:02d}")

    with CaptureQueriesContext(connection) as second_request:
        assert client.get(url).status_code == 200

    assert len(second_request) == len(first_request)


def test_shared_dashboard_filter_and_trend_partials_render_consistently(client):
    user = create_user()
    link = create_link(user)
    link.record_click()
    client.force_login(user)

    cases = (
        (
            reverse("dashboard:analytics"),
            "analytics",
            "date-range-title",
            "Filter your analytics",
            "trend-title",
        ),
        (
            reverse("dashboard:link-detail", args=[link.pk]),
            "link",
            "link-date-range-title",
            "Filter link analytics",
            "link-trend-title",
        ),
    )
    for url, prefix, title_id, filter_title, trend_title_id in cases:
        content = client.get(url).content.decode()

        assert content.count('class="dashboard-panel dashboard-filter"') == 1
        assert content.count('class="dashboard-custom-range"') == 1
        assert content.count('id="click-trend-chart"') == 1
        assert content.count('id="click-trend-summary"') == 1
        assert content.count('role="group" aria-label="Preset date ranges"') == 1

        assert f'aria-labelledby="{title_id}"' in content
        assert filter_title in content
        assert f'id="{prefix}-start-date"' in content
        assert f'for="{prefix}-start-date"' in content
        assert f'id="{prefix}-end-date"' in content
        assert f'for="{prefix}-end-date"' in content
        assert 'data-pending-label="Applying..."' in content
        assert "<span data-submit-label>Apply custom range</span>" in content
        assert f'id="{trend_title_id}"' in content

        action_match = re.search(
            r'<form\s+class="dashboard-custom-range"\s+method="get"\s+'
            r'action="([^"]+)"',
            content,
        )
        assert action_match and action_match.group(1) == url


# Shared form validation mixin regressions


def test_bootstrap_form_mixin_marks_only_fields_with_field_errors():
    empty_login = LoginForm(data={})
    assert not empty_login.is_valid()
    for field_name in ("username", "password"):
        attrs = empty_login.fields[field_name].widget.attrs
        assert "is-invalid" in attrs.get("class", "").split()
        assert attrs.get("aria-invalid") == "true"

    wrong_credentials = LoginForm(data={"username": "nobody", "password": "wrong-password"})
    assert not wrong_credentials.is_valid()
    assert list(wrong_credentials.errors) == ["__all__"]
    for field_name in ("username", "password"):
        attrs = wrong_credentials.fields[field_name].widget.attrs
        assert "is-invalid" not in attrs.get("class", "").split()
        assert "aria-invalid" not in attrs

    invalid_link = ShortURLForm(data={"destination_url": "ftp://example.com"})
    assert not invalid_link.is_valid()
    attrs = invalid_link.fields["destination_url"].widget.attrs
    assert "is-invalid" in attrs.get("class", "").split()
    assert attrs.get("aria-invalid") == "true"

    valid_link = ShortURLForm(data={"destination_url": "https://example.com/ok"})
    assert valid_link.is_valid()
    attrs = valid_link.fields["destination_url"].widget.attrs
    assert "is-invalid" not in attrs.get("class", "").split()
    assert "aria-invalid" not in attrs
