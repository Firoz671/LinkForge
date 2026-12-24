"""Automated tests for LinkForge authentication and account pages."""

from urllib.parse import quote

import pytest
from django.conf import settings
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
    assert response["Location"] == "/"

    user = User.objects.get(username="alice")
    assert user.email == "alice@example.com"
    assert user.is_active is True
    assert user.is_staff is False
    assert client.session["_auth_user_id"] == str(user.pk)
    assert client.session["_auth_user_backend"] == settings.AUTHENTICATION_BACKENDS[0]

    home = client.get("/")
    messages = [message.message for message in get_messages(home.wsgi_request)]
    assert "Welcome to LinkForge, alice! Your account is ready." in messages


def test_registration_hashes_password_with_django_hasher(client):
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
    assert response["Location"] == "/"


def test_authenticated_user_cannot_register_another_account(client):
    user = create_user()
    client.force_login(user)

    response = client.post(reverse("accounts:register"), register_data())

    assert response.status_code == 302
    assert response["Location"] == "/"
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
    assert response["Location"] == "/"


def test_authenticated_redirect_from_register_avoids_redirect_loop(client):
    client.force_login(create_user())

    relative = client.get(reverse("accounts:register"), {"next": "/accounts/register/"})
    absolute = client.get(
        reverse("accounts:register"),
        {"next": "http://testserver/accounts/register/"},
    )

    assert relative.status_code == 302
    assert relative["Location"] == "/"
    assert absolute.status_code == 302
    assert absolute["Location"] == "/"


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
    assert response["Location"] == "/"


@pytest.mark.parametrize("unsafe_next", UNSAFE_REDIRECTS)
def test_registration_rejects_unsafe_next_from_query_string(client, unsafe_next):
    response = client.post(
        f"{reverse('accounts:register')}?next={quote(unsafe_next, safe='')}",
        register_data(),
    )

    assert response.status_code == 302
    assert response["Location"] == "/"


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
    assert relative["Location"] == "/"
    assert absolute.status_code == 302
    assert absolute["Location"] == "/"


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
