# LinkForge

LinkForge is a professional, portfolio-quality Django full-stack URL shortener. It turns long,
messy URLs into clean, memorable links and will grow into a complete link management platform
with accounts, link creation, and click analytics.

> **Current status:** Phase II — Authentication & User Management. Registration, login, logout,
> and a protected account profile are live on top of the verified foundation. URL shortening,
> dashboards, and click analytics are not implemented yet and are clearly marked as coming soon.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.14 |
| Web framework | Django 6.1.4 |
| Database | SQLite |
| Templates | Django Templates |
| Frontend | HTML5, CSS3, JavaScript, Bootstrap 5.3.9 (CDN), Plus Jakarta Sans |
| Configuration | python-dotenv 1.2.4 |
| Testing | pytest 9.2.0, pytest-django 4.14.0 |
| Linting & formatting | Ruff 0.17.8 |

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| I | Project foundation, environment configuration, landing page | Complete |
| II | Authentication and user accounts (`apps.accounts`) | Complete |
| III | URL shortening (`apps.shortener`) | Planned |
| IV | Dashboard and analytics (`apps.dashboard`) | Planned |

`shortener` and `dashboard` remain placeholder packages until their phases begin. `accounts`
uses Django's built-in authentication system and built-in `User` model, so no custom user model
or extra migrations are required.

## Getting Started

### Prerequisites

- Python 3.14
- pip
- A modern web browser

### 1. Create and activate a virtual environment

PowerShell (Windows):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS / Linux:

```bash
python -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

Runtime dependencies only:

```powershell
python -m pip install -r requirements.txt
```

Development dependencies (includes pytest, pytest-django, and Ruff):

```powershell
python -m pip install -r requirements-dev.txt
```

### 3. Configure environment variables

Copy the example file and replace the placeholder secret key with a unique random value:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Paste the generated value into `.env` as `SECRET_KEY`.

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `SECRET_KEY` | Yes | — | Django secret key. The project fails fast if it is missing. |
| `DEBUG` | No | `False` | Enables debug mode. Accepts `1`, `true`, `yes`, or `on`. |
| `ALLOWED_HOSTS` | Recommended | Empty | Comma-separated list of allowed host names. |

`.env` is loaded automatically by `config/settings.py` through `python-dotenv`. Values already
present in the process environment take precedence over `.env`. Never commit `.env`; it is
excluded by `.gitignore`, along with `.venv/`, `db.sqlite3`, caches, and collected static files.

### 4. Prepare the database

```powershell
python manage.py migrate
```

### 5. Run the development server

```powershell
python manage.py runserver
```

Open <http://127.0.0.1:8000/> to view the landing page.

## Environment and Project Configuration

- `BASE_DIR` is derived from `config/settings.py`.
- `SECRET_KEY`, `DEBUG`, and `ALLOWED_HOSTS` come from environment variables.
- SQLite database at `db.sqlite3`.
- Templates are loaded from `templates/` with application template directories enabled.
- Static files use `/static/`, `static/` as the source directory, and `staticfiles/` as the
  production collection target.
- `TIME_ZONE = "Asia/Dhaka"`, `LANGUAGE_CODE = "en-us"`, and `USE_TZ = True`.
- Authentication redirect settings:
  - `LOGIN_URL = "/accounts/login/"`
  - `LOGIN_REDIRECT_URL = "/"` (landing page until the Phase IV dashboard exists)
  - `LOGOUT_REDIRECT_URL = "/"`
- The landing page is served at the named URL `home`.

## Project Structure

```text
LinkForge/
├── manage.py
├── conftest.py
├── .env.example
├── .gitignore
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── README.md
├── config/
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── apps/
│   ├── __init__.py
│   ├── accounts/          # Authentication and user accounts
│   │   ├── admin.py
│   │   ├── apps.py
│   │   ├── forms.py
│   │   ├── models.py
│   │   ├── tests.py
│   │   ├── urls.py
│   │   ├── views.py
│   │   └── migrations/__init__.py
│   ├── shortener/         # Reserved for Phase III — URL shortening
│   │   └── ...            # Standard Django app modules
│   └── dashboard/         # Reserved for Phase IV — dashboard & analytics
│       └── ...            # Standard Django app modules
├── templates/
│   ├── base.html
│   ├── home.html
│   ├── partials/
│   │   └── _icons.html
│   └── accounts/
│       ├── login.html
│       ├── profile.html
│       └── register.html
├── static/
│   ├── css/
│   │   └── style.css
│   ├── js/
│   │   └── main.js
│   └── images/
│       └── logo-mark.svg
└── tests/
    ├── __init__.py
    ├── test_home.py
    └── test_settings.py
```

Local-only files created during setup (`.env`, `.venv/`, `db.sqlite3`, `staticfiles/`, and tool
caches) are ignored by Git.

## Landing Page

The landing page uses Django Templates, Bootstrap 5, and custom CSS to present the LinkForge
product vision on top of the shared authentication-aware layout:

- Sticky, responsive navigation shared by every page. Visitors see Home, Login, and Register;
  signed-in users see Home, their username (linking to their account), and a Logout button.
  Active links are highlighted with `aria-current="page"`.
- Hero section explaining URL shortening, with a working "Create your free account" CTA and a
  Login link for visitors, or a "View your account" CTA for signed-in users.
- A product preview illustration showing a long URL becoming a short link.
- Feature cards and a three-step "How it works" section.
- A closing call-to-action panel with working registration and login links, or an account link
  when signed in. Link shortening is still marked as coming soon.
- Responsive footer and mobile navigation.

The UI respects reduced-motion preferences, includes a skip link, and maintains visible focus
styles. Placement of the hero illustration and cards adapts across desktop, tablet, and mobile
breakpoints. No URL shortening requests are live yet.

## Authentication

Phase II implements authentication and user management with Django Templates and Django's
built-in authentication system:

| URL | Name | Access | Purpose |
| --- | --- | --- | --- |
| `/accounts/register/` | `accounts:register` | Anonymous | Create an account and sign in automatically |
| `/accounts/login/` | `accounts:login` | Anonymous | Sign in with username and password |
| `/accounts/logout/` | `accounts:logout` | POST only | End the session and return to `/` |
| `/accounts/profile/` | `accounts:profile` | Signed in (`@login_required`) | View only your own account details |

### Behavior

- **Registration** collects username, email, password, and confirm password. Usernames must be
  unique (Django rejects case-insensitive duplicates), email addresses are normalized to
  lowercase and checked for case-insensitive uniqueness, and passwords are validated with
  Django's configured validators (minimum length, common password, numeric-only, and similarity
  to the username). Accounts are created with `User.objects.create_user()` so passwords are
  always hashed, and the new user is signed in automatically.
- **Login** uses Django's session authentication. Failed logins show the same generic message
  whether or not the username exists, inactive accounts are rejected, and already signed-in
  visitors are redirected away from the login and registration pages.
- **Logout** is a POST form in the navigation protected by `{% csrf_token %}`. Django's logout
  flushes the session, and the user is always redirected to `/`; `next` parameters are ignored.
- **Profile** is protected with `@login_required` and renders only the signed-in user's own
  username, email address, join date, and status. There is no lookup by user ID or query
  parameter, so other accounts cannot be viewed.
- **Flash messages** confirm registration, login, and logout and are rendered in `base.html`.

### Security measures

- Built-in `User` model, session authentication, and built-in password hashing (PBKDF2);
  no custom user model and no new migrations.
- All POST forms include CSRF tokens, and logout rejects `GET` with `405 Method Not Allowed`.
- A shared `get_safe_next_url()` helper validates `next` values with
  `url_has_allowed_host_and_scheme()` against the current host, rejects external hosts,
  protocol-relative URLs, non-HTTP schemes, control characters, and account/auth pages that
  could cause redirect loops, and otherwise falls back to `/`.
- Login and registration templates only embed a sanitized `next` value.
- Template autoescaping protects rendered usernames and email addresses.

## Development Checks

Run the standard verification commands from the project root with the virtual environment
activated:

```powershell
python manage.py check
python manage.py makemigrations
python manage.py migrate
pytest
ruff check .
ruff format --check .
```

`makemigrations` reports no changes because LinkForge uses Django's built-in `User` model and
the custom apps do not define models yet. The migrated schema contains Django's built-in admin,
auth, contenttypes, and sessions tables. The test suite uses a fast password hasher through
`conftest.py` so auth tests stay quick; a dedicated test restores the production hasher list
and verifies PBKDF2 hashing.

## Phase I Implementation Summary

- Python 3.14.0 virtual environment with pinned dependencies.
- Django 6.1.4 project (`config`) and three registered apps.
- Environment-driven settings with a fail-fast `SECRET_KEY` check.
- SQLite database and applied built-in migrations.
- Polished, responsive landing page with Bootstrap 5.3.9 via CDN and a custom brand mark.
- Nine automated pytest tests covering routing, templates, content, static file discovery, and
  core settings.
- Ruff linting and formatting checks passing.

## Phase II Implementation Summary

- User registration, login, POST-only logout, and a protected account profile built with Django
  Templates and Django's built-in authentication system.
- Reusable `RegistrationForm` and `LoginForm` with Bootstrap error styling, inline validation
  messages, and password visibility toggles.
- Shared authentication-aware navigation and flash messages in `base.html`, with a shared SVG
  icon sprite in `templates/partials/_icons.html`.
- Auth-aware landing page with functional registration, login, and account calls to action.
- Safe `next` redirect handling with case-insensitive email uniqueness, CSRF protection, and
  open-redirect and redirect-loop prevention.
- 165 automated pytest tests covering registration, login, logout, redirect safety, navigation,
  access control, profile privacy, messages, and CSRF enforcement.
- Ruff linting and formatting checks passing.
