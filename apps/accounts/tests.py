"""Automated tests for LinkForge authentication and account pages."""

import re
from urllib.parse import quote, urlsplit

import pytest
from django.conf import global_settings, settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import identify_hasher
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

User = get_user_model()

STRONG_PASSWORD = "Quartz-Meadow-58-Lantern"
OTHER_STRONG_PASSWORD = "Violet-Harbor-42-Tide"

UNSAFE_REDIRECTS = [
    "https://evil.example/phish",
    "http://evil.example/",
    "//evil.example/path",
    "/\\evil.example",
    "///evil.example",
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "http://testserver.evil.example/",
    "/\r\nhttps://evil.example",
    "/accounts/profile/\r\nX-Injected: 1",
    "/\thttps://evil.example",
    "\x00//evil.example",
]


def register_data(**overrides):
    data = {
        "username": "alice",
        "email": "alice@example.com",
        "password1": STRONG_PASSWORD,
        "password2": STRONG_PASSWORD,
    }
    data.update(overrides)
    return data


def create_user(username="existing", email="existing@example.com", password=OTHER_STRONG_PASSWORD):
    return User.objects.create_user(username=username, email=email, password=password)


# Registration


def test_register_url_resolves():
    assert reverse("accounts:register") == "/accounts/register/"


def test_register_page_renders_for_anonymous_users(client):
    response = client.get(reverse("accounts:register"))
    template_names = [template.name for template in response.templates]
    content = response.content.decode()

    assert response.status_code == 200
    assert "accounts/register.html" in template_names
    assert "base.html" in template_names
    assert 'name="username"' in content
    assert 'name="email"' in content
    assert 'name="password1"' in content
    assert 'name="password2"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert "Create your account" in content
    assert "LinkForge" in content


def test_successful_registration_creates_user_logs_in_and_redirects(client):
    response = client.post(reverse("accounts:register"), register_data())

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"

    user = User.objects.get(username="alice")
    assert user.email == "alice@example.com"
    assert user.password != STRONG_PASSWORD
    assert user.is_active is True
    assert user.is_staff is False
    assert client.session["_auth_user_id"] == str(user.pk)
    assert client.session["_auth_user_backend"] == settings.AUTHENTICATION_BACKENDS[0]

    home = client.get("/")
    messages = [message.message for message in get_messages(home.wsgi_request)]
    assert "Welcome to LinkForge, alice! Your account is ready." in messages


def test_registration_hashes_password_with_django_hasher(client, settings):
    settings.PASSWORD_HASHERS = list(global_settings.PASSWORD_HASHERS)
    client.post(reverse("accounts:register"), register_data())
    user = User.objects.get(username="alice")

    assert user.password != STRONG_PASSWORD
    assert STRONG_PASSWORD not in user.password
    assert user.password.startswith("pbkdf2_sha256$")
    assert identify_hasher(user.password).algorithm == "pbkdf2_sha256"
    assert user.check_password(STRONG_PASSWORD) is True
    assert user.check_password("Wrong-Password-99") is False


def test_registration_normalizes_email_to_lowercase(client):
    response = client.post(
        reverse("accounts:register"),
        register_data(email="Alice.Mixed@Example.COM"),
    )

    assert response.status_code == 302
    user = User.objects.get(username="alice")
    assert user.email == "alice.mixed@example.com"


@pytest.mark.parametrize("duplicate", ["existing", "EXISTING", "Existing"])
def test_duplicate_username_is_rejected(client, duplicate):
    create_user(username="existing", email="existing@example.com")

    response = client.post(
        reverse("accounts:register"),
        register_data(username=duplicate, email="new@example.com"),
    )

    assert response.status_code == 200
    assert "username" in response.context["form"].errors
    assert User.objects.count() == 1
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize(
    "duplicate_email",
    [
        "existing@example.com",
        "Existing@Example.com",
        "EXISTING@EXAMPLE.COM",
        "existing@Example.COM",
    ],
)
def test_duplicate_email_is_rejected_case_insensitively(client, duplicate_email):
    create_user(username="existing", email="existing@example.com")

    response = client.post(
        reverse("accounts:register"),
        register_data(username="bob", email=duplicate_email),
    )

    assert response.status_code == 200
    form = response.context["form"]
    assert "email" in form.errors
    assert "already exists" in form.errors["email"][0].lower()
    assert User.objects.count() == 1
    assert "_auth_user_id" not in client.session


def test_duplicate_email_check_handles_existing_mixed_case_email(client):
    User.objects.create_user(
        username="existing",
        email="Mixed.Case@Example.com",
        password=OTHER_STRONG_PASSWORD,
    )

    response = client.post(
        reverse("accounts:register"),
        register_data(username="bob", email="mixed.case@example.com"),
    )

    assert response.status_code == 200
    assert "email" in response.context["form"].errors
    assert User.objects.count() == 1


def test_invalid_email_is_rejected(client):
    response = client.post(
        reverse("accounts:register"),
        register_data(email="not-an-email"),
    )

    assert response.status_code == 200
    assert "email" in response.context["form"].errors
    assert User.objects.count() == 0


def test_password_mismatch_is_rejected(client):
    response = client.post(
        reverse("accounts:register"),
        register_data(password2="Different-Passw0rd-77"),
    )

    assert response.status_code == 200
    form = response.context["form"]
    assert "password2" in form.errors
    assert "match" in form.errors["password2"][0].lower()
    content = response.content.decode()
    assert "is-invalid" in content
    assert "match" in content.lower()
    assert User.objects.count() == 0
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize(
    ("password", "expected_error"),
    [
        ("Ab1!xyz", "at least 8 characters"),
        ("password123", "too common"),
        ("8473629105", "entirely numeric"),
        ("alice2026", "too similar"),
    ],
)
def test_invalid_passwords_are_rejected(client, password, expected_error):
    response = client.post(
        reverse("accounts:register"),
        register_data(password1=password, password2=password),
    )

    assert response.status_code == 200
    form = response.context["form"]
    assert "password2" in form.errors
    assert expected_error in " ".join(form.errors["password2"]).lower()
    assert expected_error in response.content.decode().lower()
    assert User.objects.count() == 0
    assert "_auth_user_id" not in client.session


def test_registration_requires_all_fields(client):
    response = client.post(reverse("accounts:register"), {})

    assert response.status_code == 200
    form = response.context["form"]
    assert set(form.errors) == {"username", "email", "password1", "password2"}
    assert User.objects.count() == 0


def test_authenticated_user_is_redirected_away_from_register(client):
    client.force_login(create_user())

    response = client.get(reverse("accounts:register"))

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_authenticated_user_cannot_register_another_account(client):
    user = create_user()
    client.force_login(user)

    response = client.post(reverse("accounts:register"), register_data())

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert User.objects.count() == 1
    assert client.session["_auth_user_id"] == str(user.pk)


def test_authenticated_redirect_from_register_honors_safe_next(client):
    client.force_login(create_user())

    response = client.get(reverse("accounts:register"), {"next": "/accounts/profile/"})

    assert response.status_code == 302
    assert response["Location"] == "/accounts/profile/"


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_authenticated_redirect_from_register_rejects_unsafe_next(client, unsafe_next):
    client.force_login(create_user())

    response = client.get(reverse("accounts:register"), {"next": unsafe_next})

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_authenticated_redirect_from_register_avoids_redirect_loop(client):
    client.force_login(create_user())

    relative = client.get(reverse("accounts:register"), {"next": "/accounts/register/"})
    absolute = client.get(
        reverse("accounts:register"),
        {"next": "http://testserver/accounts/register/"},
    )

    assert relative.status_code == 302
    assert relative["Location"] == "/dashboard/"
    assert absolute.status_code == 302
    assert absolute["Location"] == "/dashboard/"


def test_registration_honors_safe_next_from_query_string(client):
    response = client.post(
        f"{reverse('accounts:register')}?next=/accounts/profile/",
        register_data(),
    )

    assert response.status_code == 302
    assert response["Location"] == "/accounts/profile/"


def test_registration_honors_safe_next_from_post_data(client):
    response = client.post(
        reverse("accounts:register"),
        register_data(next="/accounts/profile/"),
    )

    assert response.status_code == 302
    assert response["Location"] == "/accounts/profile/"


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_registration_rejects_unsafe_next_from_post_data(client, unsafe_next):
    response = client.post(
        reverse("accounts:register"),
        register_data(next=unsafe_next),
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_registration_rejects_unsafe_next_from_query_string(client, unsafe_next):
    response = client.post(
        f"{reverse('accounts:register')}?next={quote(unsafe_next, safe='')}",
        register_data(),
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_registration_ignores_next_pointing_back_to_register_page(client):
    relative = client.post(
        reverse("accounts:register"),
        register_data(next="/accounts/register/"),
    )
    absolute = client.post(
        reverse("accounts:register"),
        register_data(next="http://testserver/accounts/register/"),
    )

    assert relative.status_code == 302
    assert relative["Location"] == "/dashboard/"
    assert absolute.status_code == 302
    assert absolute["Location"] == "/dashboard/"


def test_register_page_only_embeds_safe_next_value(client):
    base_url = reverse("accounts:register")

    safe = client.get(base_url, {"next": "/accounts/profile/"})
    unsafe = client.get(base_url, {"next": "https://evil.example/phish"})

    assert 'name="next" value="/accounts/profile/"' in safe.content.decode()
    assert 'name="next"' not in unsafe.content.decode()


def test_registration_post_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)

    response = csrf_client.post(reverse("accounts:register"), register_data())

    assert response.status_code == 403
    assert User.objects.count() == 0


def test_registration_post_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("accounts:register"))
    token = page.cookies["csrftoken"].value

    response = csrf_client.post(
        reverse("accounts:register"),
        {**register_data(), "csrfmiddlewaretoken": token},
    )

    assert response.status_code == 302
    assert User.objects.filter(username="alice").exists()


# Login


def test_login_url_resolves():
    assert reverse("accounts:login") == "/accounts/login/"


def test_login_page_renders_for_anonymous_users(client):
    response = client.get(reverse("accounts:login"))
    template_names = [template.name for template in response.templates]
    content = response.content.decode()

    assert response.status_code == 200
    assert "accounts/login.html" in template_names
    assert "base.html" in template_names
    assert 'name="username"' in content
    assert 'name="password"' in content
    assert 'name="csrfmiddlewaretoken"' in content
    assert "Login to LinkForge" in content
    assert 'href="/accounts/register/"' in content


def test_successful_login_authenticates_and_redirects(client):
    user = create_user(username="alice", email="alice@example.com")

    response = client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": OTHER_STRONG_PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert client.session["_auth_user_id"] == str(user.pk)
    assert client.session["_auth_user_backend"] == settings.AUTHENTICATION_BACKENDS[0]

    home = client.get("/")
    messages = [message.message for message in get_messages(home.wsgi_request)]
    assert "Welcome back, alice!" in messages


def test_invalid_login_does_not_reveal_whether_username_exists(client):
    create_user(username="alice", email="alice@example.com")

    wrong_password = client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": "Wrong-Password-99"},
    )
    unknown_user = client.post(
        reverse("accounts:login"),
        {"username": "nobody", "password": OTHER_STRONG_PASSWORD},
    )

    assert wrong_password.status_code == 200
    assert unknown_user.status_code == 200
    wrong_errors = wrong_password.context["form"].non_field_errors()
    unknown_errors = unknown_user.context["form"].non_field_errors()
    assert wrong_errors == unknown_errors
    assert "correct username and password" in wrong_errors[0].lower()
    assert "correct username and password" in wrong_password.content.decode().lower()
    assert "_auth_user_id" not in client.session


def test_login_requires_username_and_password(client):
    response = client.post(reverse("accounts:login"), {})

    assert response.status_code == 200
    assert set(response.context["form"].errors) == {"username", "password"}
    assert "_auth_user_id" not in client.session


def test_inactive_user_cannot_login(client):
    user = create_user(username="alice", email="alice@example.com")
    user.is_active = False
    user.save(update_fields=["is_active"])

    response = client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": OTHER_STRONG_PASSWORD},
    )

    assert response.status_code == 200
    errors = response.context["form"].non_field_errors()
    assert "correct username and password" in errors[0].lower()
    assert "_auth_user_id" not in client.session


def test_authenticated_user_is_redirected_away_from_login(client):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    response = client.get(reverse("accounts:login"))

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_authenticated_user_cannot_switch_accounts_through_login(client):
    alice = create_user(username="alice", email="alice@example.com")
    create_user(username="bob", email="bob@example.com", password=STRONG_PASSWORD)
    client.force_login(alice)

    response = client.post(
        reverse("accounts:login"),
        {"username": "bob", "password": STRONG_PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert client.session["_auth_user_id"] == str(alice.pk)


def test_authenticated_login_redirect_honors_safe_next(client):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    response = client.get(reverse("accounts:login"), {"next": "/accounts/profile/"})

    assert response.status_code == 302
    assert response["Location"] == "/accounts/profile/"


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_authenticated_login_redirect_rejects_unsafe_next(client, unsafe_next):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    response = client.get(reverse("accounts:login"), {"next": unsafe_next})

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


@pytest.mark.parametrize(
    "loop_next",
    [
        "/accounts/login/",
        "/accounts/register/",
        "/accounts/logout/",
        "http://testserver/accounts/login/",
    ],
)
def test_authenticated_login_redirect_avoids_auth_redirect_loops(client, loop_next):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    response = client.get(reverse("accounts:login"), {"next": loop_next})

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_login_honors_safe_next_from_query_string(client):
    create_user(username="alice", email="alice@example.com")

    response = client.post(
        f"{reverse('accounts:login')}?next=/accounts/profile/",
        {"username": "alice", "password": OTHER_STRONG_PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/accounts/profile/"
    assert "_auth_user_id" in client.session


def test_login_honors_safe_next_from_post_data(client):
    create_user(username="alice", email="alice@example.com")
    next_url = "/accounts/profile/?tab=security"

    response = client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": OTHER_STRONG_PASSWORD, "next": next_url},
    )

    assert response.status_code == 302
    assert response["Location"] == next_url
    assert "_auth_user_id" in client.session


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_login_rejects_unsafe_next_from_post_data(client, unsafe_next):
    create_user(username="alice", email="alice@example.com")

    response = client.post(
        reverse("accounts:login"),
        {
            "username": "alice",
            "password": OTHER_STRONG_PASSWORD,
            "next": unsafe_next,
        },
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert "_auth_user_id" in client.session


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_login_rejects_unsafe_next_from_query_string(client, unsafe_next):
    create_user(username="alice", email="alice@example.com")

    response = client.post(
        f"{reverse('accounts:login')}?next={quote(unsafe_next, safe='')}",
        {"username": "alice", "password": OTHER_STRONG_PASSWORD},
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"
    assert "_auth_user_id" in client.session


@pytest.mark.parametrize(
    "loop_next",
    ["/accounts/login/", "/accounts/register/", "/accounts/logout/"],
)
def test_login_ignores_next_pointing_to_auth_pages(client, loop_next):
    create_user(username="alice", email="alice@example.com")

    response = client.post(
        reverse("accounts:login"),
        {
            "username": "alice",
            "password": OTHER_STRONG_PASSWORD,
            "next": loop_next,
        },
    )

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_login_page_only_embeds_safe_next_value(client):
    base_url = reverse("accounts:login")

    safe = client.get(base_url, {"next": "/accounts/profile/"})
    unsafe = client.get(base_url, {"next": "https://evil.example/phish"})

    assert 'name="next" value="/accounts/profile/"' in safe.content.decode()
    assert 'name="next"' not in unsafe.content.decode()


def test_auth_pages_preserve_safe_next_in_cross_links(client):
    login_page = client.get(reverse("accounts:login"), {"next": "/accounts/profile/"})
    register_page = client.get(reverse("accounts:register"), {"next": "/accounts/profile/"})

    assert 'href="/accounts/register/?next=/accounts/profile/"' in login_page.content.decode()
    assert 'href="/accounts/login/?next=/accounts/profile/"' in register_page.content.decode()


def test_login_post_without_csrf_token_is_rejected():
    create_user(username="alice", email="alice@example.com")
    csrf_client = Client(enforce_csrf_checks=True)

    response = csrf_client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": OTHER_STRONG_PASSWORD},
    )

    assert response.status_code == 403
    assert "_auth_user_id" not in csrf_client.session


def test_login_post_with_csrf_token_succeeds():
    create_user(username="alice", email="alice@example.com")
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("accounts:login"))
    token = page.cookies["csrftoken"].value

    response = csrf_client.post(
        reverse("accounts:login"),
        {
            "username": "alice",
            "password": OTHER_STRONG_PASSWORD,
            "csrfmiddlewaretoken": token,
        },
    )

    assert response.status_code == 302
    assert "_auth_user_id" in csrf_client.session


# Logout


def test_logout_url_resolves():
    assert reverse("accounts:logout") == "/accounts/logout/"


def test_post_logout_signs_user_out_and_redirects_home(client):
    user = create_user(username="alice", email="alice@example.com")
    client.force_login(user)

    response = client.post(reverse("accounts:logout"))

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in client.session

    home = client.get("/")
    messages = [message.message for message in get_messages(home.wsgi_request)]
    assert "You have been logged out successfully." in messages


def test_logout_terminates_session_and_invalidates_old_cookie(client):
    user = create_user(username="alice", email="alice@example.com")
    client.force_login(user)
    old_session_key = client.session.session_key

    response = client.post(reverse("accounts:logout"))

    assert response.status_code == 302
    assert "_auth_user_id" not in client.session
    assert client.session.session_key != old_session_key

    stale_client = Client()
    stale_client.cookies[settings.SESSION_COOKIE_NAME] = old_session_key
    login_page = stale_client.get(reverse("accounts:login"))
    assert login_page.status_code == 200


def test_get_logout_is_rejected(client):
    user = create_user(username="alice", email="alice@example.com")
    client.force_login(user)

    response = client.get(reverse("accounts:logout"))

    assert response.status_code == 405
    assert client.session["_auth_user_id"] == str(user.pk)


def test_anonymous_get_logout_is_rejected(client):
    response = client.get(reverse("accounts:logout"))

    assert response.status_code == 405


def test_logout_post_without_csrf_token_is_rejected():
    csrf_client = Client(enforce_csrf_checks=True)
    user = create_user(username="alice", email="alice@example.com")
    csrf_client.force_login(user)

    response = csrf_client.post(reverse("accounts:logout"))

    assert response.status_code == 403
    assert csrf_client.session["_auth_user_id"] == str(user.pk)


def test_logout_post_with_csrf_token_succeeds():
    csrf_client = Client(enforce_csrf_checks=True)
    page = csrf_client.get(reverse("accounts:login"))
    token = page.cookies["csrftoken"].value
    user = create_user(username="alice", email="alice@example.com")
    csrf_client.force_login(user)

    response = csrf_client.post(
        reverse("accounts:logout"),
        {"csrfmiddlewaretoken": token},
    )

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in csrf_client.session


@pytest.mark.parametrize(
    "target",
    [
        "/accounts/profile/",
        "/accounts/logout/",
        "https://evil.example/phish",
        "//evil.example/path",
        "/\\evil.example",
    ],
)
def test_logout_always_redirects_to_landing_page(client, target):
    user = create_user(username="alice", email="alice@example.com")
    client.force_login(user)

    response = client.post(
        f"{reverse('accounts:logout')}?next={quote(target, safe='')}",
    )

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in client.session


def test_logout_ignores_next_in_post_data(client):
    user = create_user(username="alice", email="alice@example.com")
    client.force_login(user)

    response = client.post(
        reverse("accounts:logout"),
        {"next": "https://evil.example/phish"},
    )

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in client.session


# Authentication-aware navigation, messages, and profile access control


def extract_header(html):
    match = re.search(r"<header\b.*?</header>", html, re.DOTALL)
    assert match is not None, "Expected the shared navigation header in the response"
    return match.group(0)


def find_anchor(header, href, text=None):
    pattern = rf'<a\b[^>]*\bhref="{re.escape(href)}"[^>]*>.*?</a>'
    for match in re.finditer(pattern, header, re.DOTALL):
        anchor = match.group(0)
        if text is None or anchor.endswith(f">{text}</a>"):
            return anchor
    return None


def assert_active_link(header, href, *, active, text=None):
    anchor = find_anchor(header, href, text=text)
    assert anchor is not None, f"Expected a navigation link to {href}"
    opening_tag = anchor.split(">", 1)[0]
    assert (" active" in opening_tag) is active
    assert ('aria-current="page"' in opening_tag) is active


def test_profile_url_resolves():
    assert reverse("accounts:profile") == "/accounts/profile/"


def test_anonymous_navigation_shows_home_login_and_register(client):
    response = client.get(reverse("home"))
    header = extract_header(response.content.decode())

    assert ">Home</a>" in find_anchor(header, "/", text="Home")
    assert ">Login</a>" in find_anchor(header, "/accounts/login/", text="Login")
    assert ">Register</a>" in find_anchor(header, "/accounts/register/", text="Register")
    assert "/accounts/logout/" not in header
    assert "/accounts/profile/" not in header
    assert "Logout" not in header
    assert "csrfmiddlewaretoken" not in header

    assert_active_link(header, "/", active=True, text="Home")
    assert_active_link(header, "/accounts/login/", active=False, text="Login")
    assert_active_link(header, "/accounts/register/", active=False, text="Register")
    assert header.count('aria-current="page"') == 1


def test_authenticated_navigation_shows_username_and_post_logout_form(client):
    client.force_login(create_user(username="alice", email="alice@example.com"))
    response = client.get(reverse("home"))
    header = extract_header(response.content.decode())

    chip = find_anchor(header, "/accounts/profile/")
    assert chip is not None
    assert "alice" in chip
    assert ">A</span>" in chip
    assert "/accounts/login/" not in header
    assert "/accounts/register/" not in header

    form_match = re.search(
        r'<form\b[^>]*action="/accounts/logout/"[^>]*>.*?</form>', header, re.DOTALL
    )
    assert form_match is not None
    logout_form = form_match.group(0)
    assert 'method="post"' in logout_form
    assert 'name="csrfmiddlewaretoken"' in logout_form
    assert "Logout" in logout_form


def test_login_page_marks_login_active(client):
    header = extract_header(client.get(reverse("accounts:login")).content.decode())

    assert find_anchor(header, "/", text="Home") is not None
    assert_active_link(header, "/", active=False, text="Home")
    assert_active_link(header, "/accounts/login/", active=True, text="Login")
    assert_active_link(header, "/accounts/register/", active=False, text="Register")
    assert header.count('aria-current="page"') == 1


def test_register_page_marks_register_active(client):
    header = extract_header(client.get(reverse("accounts:register")).content.decode())

    assert find_anchor(header, "/", text="Home") is not None
    assert_active_link(header, "/", active=False, text="Home")
    assert_active_link(header, "/accounts/login/", active=False, text="Login")
    assert_active_link(header, "/accounts/register/", active=True, text="Register")
    assert header.count('aria-current="page"') == 1


def test_authenticated_navigation_active_states(client):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    home_header = extract_header(client.get(reverse("home")).content.decode())
    assert_active_link(home_header, "/", active=True, text="Home")
    assert_active_link(home_header, "/accounts/profile/", active=False)
    assert home_header.count('aria-current="page"') == 1

    profile_header = extract_header(client.get(reverse("accounts:profile")).content.decode())
    assert_active_link(profile_header, "/", active=False, text="Home")
    assert_active_link(profile_header, "/accounts/profile/", active=True)
    assert profile_header.count('aria-current="page"') == 1


def test_shared_navigation_links_resolve(client):
    anonymous = client.get(reverse("home"))
    anonymous_header = extract_header(anonymous.content.decode())
    anonymous_hrefs = set(re.findall(r'<a\b[^>]*\bhref="(/[^"]*)"', anonymous_header))
    assert anonymous_hrefs == {"/", "/accounts/login/", "/accounts/register/"}
    for href in anonymous_hrefs:
        assert client.get(href).status_code == 200

    client.force_login(create_user(username="alice", email="alice@example.com"))
    authenticated = client.get(reverse("home"))
    authenticated_header = extract_header(authenticated.content.decode())
    authenticated_hrefs = set(re.findall(r'<a\b[^>]*\bhref="(/[^"]*)"', authenticated_header))
    assert authenticated_hrefs == {"/", "/dashboard/", "/links/", "/accounts/profile/"}
    for href in authenticated_hrefs:
        assert client.get(href).status_code == 200


def test_navigation_logout_form_submits_with_csrf_token():
    csrf_client = Client(enforce_csrf_checks=True)
    user = create_user(username="alice", email="alice@example.com")
    csrf_client.force_login(user)
    page = csrf_client.get(reverse("home"))
    header = extract_header(page.content.decode())
    form_match = re.search(
        r'<form\b[^>]*action="/accounts/logout/"[^>]*>.*?</form>', header, re.DOTALL
    )
    assert form_match is not None
    token_match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form_match.group(0))
    assert token_match is not None

    response = csrf_client.post(
        reverse("accounts:logout"),
        {"csrfmiddlewaretoken": token_match.group(1)},
    )

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in csrf_client.session


def test_registration_success_message_is_rendered_on_dashboard(client):
    response = client.post(reverse("accounts:register"), register_data(), follow=True)

    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain[-1][0] == "/dashboard/"
    assert "Welcome to LinkForge, alice! Your account is ready." in content
    assert "alert-success" in content


def test_login_success_message_is_rendered_on_dashboard(client):
    create_user(username="alice", email="alice@example.com")

    response = client.post(
        reverse("accounts:login"),
        {"username": "alice", "password": OTHER_STRONG_PASSWORD},
        follow=True,
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert response.redirect_chain[-1][0] == "/dashboard/"
    assert "Welcome back, alice!" in content
    assert "alert-success" in content


def test_logout_success_message_is_rendered_on_landing_page(client):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    response = client.post(reverse("accounts:logout"), follow=True)

    content = response.content.decode()
    assert response.status_code == 200
    assert "You have been logged out successfully." in content
    assert "alert-success" in content


def test_profile_requires_login(client):
    response = client.get(reverse("accounts:profile"))

    assert response.status_code == 302
    assert response["Location"] == "/accounts/login/?next=/accounts/profile/"


def test_login_round_trip_returns_user_to_profile(client):
    create_user(username="alice", email="alice@example.com")

    protected = client.get(reverse("accounts:profile"))
    assert protected.status_code == 302
    login_url = protected["Location"]

    login_page = client.get(login_url)
    assert 'name="next" value="/accounts/profile/"' in login_page.content.decode()

    logged_in = client.post(
        login_url,
        {
            "username": "alice",
            "password": OTHER_STRONG_PASSWORD,
            "next": "/accounts/profile/",
        },
    )

    assert logged_in.status_code == 302
    assert logged_in["Location"] == "/accounts/profile/"

    profile = client.get(logged_in["Location"])
    assert profile.status_code == 200
    template_names = [template.name for template in profile.templates]
    assert "accounts/profile.html" in template_names
    assert "base.html" in template_names
    assert "Welcome, alice." in profile.content.decode()


def test_profile_shows_only_the_signed_in_users_details(client):
    alice = create_user(username="alice", email="alice@example.com")
    create_user(
        username="zara_private",
        email="zara.private@example.com",
        password=STRONG_PASSWORD,
    )
    client.force_login(alice)

    response = client.get(reverse("accounts:profile"))

    content = response.content.decode()
    assert response.status_code == 200
    assert response.context["user"] == alice
    assert "alice@example.com" in content
    assert "Member since" in content
    assert "zara_private" not in content
    assert "zara.private@example.com" not in content
    assert OTHER_STRONG_PASSWORD not in content
    assert alice.password not in content


def test_profile_ignores_query_parameters_and_unknown_user_paths(client):
    alice = create_user(username="alice", email="alice@example.com")
    create_user(
        username="zara_private",
        email="zara.private@example.com",
        password=STRONG_PASSWORD,
    )
    client.force_login(alice)

    filtered = client.get(reverse("accounts:profile"), {"user": "zara_private"})
    assert filtered.status_code == 200
    assert "alice@example.com" in filtered.content.decode()
    assert "zara_private" not in filtered.content.decode()

    other_profile = client.get(f"{reverse('accounts:profile')}999/")
    assert other_profile.status_code == 404


def test_profile_escapes_user_supplied_values(client):
    user = User.objects.create_user(
        username="<b>bold</b>",
        email="<i>email@example.com</i>",
        password=OTHER_STRONG_PASSWORD,
    )
    client.force_login(user)

    response = client.get(reverse("accounts:profile"))

    content = response.content.decode()
    assert "<b>bold</b>" not in content
    assert "&lt;b&gt;bold&lt;/b&gt;" in content
    assert "<i>email@example.com</i>" not in content
    assert "&lt;i&gt;email@example.com&lt;/i&gt;" in content


def test_profile_redirect_flow_does_not_allow_external_redirect(client):
    create_user(username="alice", email="alice@example.com")

    protected = client.get(reverse("accounts:profile"), {"next": "https://evil.example/phish"})
    assert protected.status_code == 302
    login_url = protected["Location"]
    assert login_url.startswith("/accounts/login/?next=/accounts/profile/")

    logged_in = client.post(
        login_url,
        {
            "username": "alice",
            "password": OTHER_STRONG_PASSWORD,
            "next": "/accounts/profile/?next=https://evil.example/phish",
        },
    )

    assert logged_in.status_code == 302
    destination = urlsplit(logged_in["Location"])
    assert destination.scheme == ""
    assert destination.netloc == ""
    assert destination.path == "/accounts/profile/"

    profile = client.get(logged_in["Location"])
    assert profile.status_code == 200
    assert "Welcome, alice." in profile.content.decode()
    assert "evil.example" not in profile.content.decode()


def test_anonymous_landing_page_offers_guest_form_and_optional_auth_ctas(client):
    response = client.get(reverse("home"))
    content = response.content.decode()

    assert response.status_code == 200
    assert content.count('href="/accounts/register/"') >= 3
    assert content.count('href="/accounts/login/"') >= 3
    assert "No account needed to start" in content
    assert "Create your free account" in content
    assert "Ready to shorten your first link?" in content
    assert "Link shortening is live" in content
    assert "Link shortening, click counts, and the analytics dashboard are live." in content
    assert "Link shortening is not live just yet." not in content
    assert 'action="/"' in content
    assert 'name="destination_url"' in content
    assert 'href="/links/"' in content
    assert 'href="/links/new/"' not in content
    assert 'href="/dashboard/"' not in content


def test_authenticated_landing_page_offers_account_ctas(client):
    client.force_login(create_user(username="alice", email="alice@example.com"))

    response = client.get(reverse("home"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "Welcome back, alice" in content
    assert "Ready to forge your next link?" in content
    assert "Your link library is ready." in content
    assert content.count('href="/links/new/"') >= 2
    assert content.count('href="/links/"') >= 3
    assert content.count('href="/dashboard/"') >= 3
    assert "Open dashboard" in content
    assert 'href="/accounts/profile/"' in content
    assert 'href="/accounts/login/"' not in content
    assert 'href="/accounts/register/"' not in content
    assert "Link shortening, click counts, and the analytics dashboard are live." in content
    assert "Link shortening is not live just yet." not in content
    assert "coming in a future phase" not in content
