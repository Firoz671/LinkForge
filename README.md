# LinkForge

LinkForge is a professional, portfolio-quality Django full-stack URL shortener. It turns long,
messy URLs into clean, memorable links with user accounts, owner-scoped link management,
reliable redirects, and automatic click tracking. A dedicated dashboard and detailed analytics
are planned for Phase IV.

> **Current status:** Phase III — URL Shortening. Registration, login, logout, and account
> profiles are live alongside short-link creation, editing, deletion, public redirects, click
> tracking, and a protected link library. The dashboard and detailed analytics are not
> implemented yet and are clearly marked as coming soon.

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
| III | URL shortening and click tracking (`apps.shortener`) | Complete |
| IV | Dashboard and analytics (`apps.dashboard`) | Planned |

`apps.shortener` implements short links, destination validation, public redirects,
owner-scoped link management, click tracking, admin integration, and three migrations.
`apps.dashboard` remains a placeholder package until Phase IV. `accounts` uses Django's built-in
authentication system and built-in `User` model, so no custom user model is required.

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
│   ├── shortener/         # URL shortening, redirects, and click tracking
│   │   ├── admin.py
│   │   ├── apps.py
│   │   ├── codes.py
│   │   ├── forms.py
│   │   ├── models.py
│   │   ├── tests.py
│   │   ├── urls.py
│   │   ├── validators.py
│   │   ├── views.py
│   │   └── migrations/
│   │       ├── __init__.py
│   │       ├── 0001_initial.py
│   │       ├── 0002_alter_shorturl_destination_url.py
│   │       └── 0003_shorturl_click_count_click.py
│   └── dashboard/         # Reserved for Phase IV — dashboard & analytics
│       └── ...            # Standard Django app modules
├── templates/
│   ├── base.html
│   ├── home.html
│   ├── partials/
│   │   └── _icons.html
│   ├── accounts/
│   │   ├── login.html
│   │   ├── profile.html
│   │   └── register.html
│   └── shortener/
│       ├── link_confirm_delete.html
│       ├── link_form.html
│       └── link_list.html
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

The landing page uses Django Templates, Bootstrap 5, and custom CSS to present LinkForge on top
of the shared authentication-aware layout:

- Sticky, responsive navigation shared by every page. Visitors see Home, Login, and Register;
  signed-in users see Home, Links, their username (linking to their account), and a Logout
  button. The Links entry highlights on the link library, creation, edit, and delete pages.
  Active links are highlighted with `aria-current="page"`.
- Hero section explaining URL shortening, with working registration and login CTAs for
  visitors, or "Shorten a URL" and "View your links" CTAs for signed-in users.
- A product preview illustration showing a long URL becoming a seven-character short link with
  fast redirects and click tracking.
- Feature cards and a three-step "How it works" section describing short-link creation,
  management, and automatic click counts.
- A closing call-to-action panel with registration and login links for visitors, or link
  creation and library actions when signed in. Copy notes that link shortening and click counts
  are live while the detailed analytics dashboard is planned for a future phase.
- Responsive footer with auth-aware links and a "What's live" list, plus mobile navigation.

The link library includes copy-to-clipboard buttons that use the Clipboard API with a fallback
and show temporary "Copied" feedback. The UI respects reduced-motion preferences, includes a
skip link, and maintains visible focus styles. Placement of the hero illustration and cards
adapts across desktop, tablet, and mobile breakpoints.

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
  no custom user model and no auth-specific migrations.
- All POST forms include CSRF tokens, and logout rejects `GET` with `405 Method Not Allowed`.
- A shared `get_safe_next_url()` helper validates `next` values with
  `url_has_allowed_host_and_scheme()` against the current host, rejects external hosts,
  protocol-relative URLs, non-HTTP schemes, control characters, and account/auth pages that
  could cause redirect loops, and otherwise falls back to `/`.
- Login and registration templates only embed a sanitized `next` value.
- Template autoescaping protects rendered usernames and email addresses.

## URL Shortening (Phase III)

Phase III adds a URL shortening engine in `apps.shortener` with owner-scoped link management,
public redirects, click tracking, and Django admin integration.

| URL | Name | Access | Purpose |
| --- | --- | --- | --- |
| `/links/` | `shortener:list` | Signed in | List your own short links, newest first, with click counts |
| `/links/new/` | `shortener:create` | Signed in | Validate and shorten a destination URL |
| `/links/<int:pk>/edit/` | `shortener:edit` | Signed in, owner only | Change the destination of an owned link |
| `/links/<int:pk>/delete/` | `shortener:delete` | Signed in, owner only | Confirm (GET) or delete (POST) an owned link |
| `/<short_code>` | `shortener:redirect` | Public | Redirect a seven-character code to its destination |
| `/admin/` | `admin:index` | Staff | Inspect short links and read-only click records |

Short links use paths such as `/Ab12Cd9`. The public redirect pattern is included last in
`config/urls.py`, after the home, accounts, and admin routes, and matches only exactly seven
ASCII letters or digits.

### Models and short codes

- `ShortURL` stores an `owner` foreign key to the built-in `User` model (`related_name="short_urls"`),
  a validated `destination_url` of up to 2,048 characters, a unique seven-character `short_code`,
  a `click_count` defaulting to zero, and created/updated timestamps. Links are ordered newest
  first and indexed by `(owner, -created_at)`.
- `Click` stores the linked `ShortURL` (`related_name="clicks"`, cascade delete) and an indexed
  `clicked_at` timestamp. Click rows intentionally contain no IP address, user agent, or other
  personal data. Clicks are ordered newest first and indexed by `(short_url, -clicked_at)`.
- Short codes are seven case-sensitive Base62 characters from `A-Z`, `a-z`, and `0-9`, generated
  with `django.utils.crypto.get_random_string()`. Uniqueness is enforced by the database.
- `ShortURLManager.create_short_url()` retries collisions up to ten times, catching
  `IntegrityError` outside the relevant atomic block so a failed insert releases its savepoint
  before the next attempt. Exhaustion raises `ShortCodeGenerationError`, which the creation view
  turns into a form error and logs.

### Destination validation

- Submitted destinations must be absolute `http://` or `https://` URLs of at most 2,048
  characters. Scheme-less, relative, protocol-relative, and non-HTTP(S) URLs (including `ftp`,
  `ftps`, `mailto`, `tel`, `file`, `data`, `javascript`, and `vbscript`) are rejected.
- Embedded usernames or passwords, control characters, whitespace and newlines, backslashes,
  malformed hosts or ports, and malformed percent-escapes are rejected. The form trims leading
  and trailing whitespace before validation.
- Validation is applied through `validate_destination_url()` on both the model field and the
  form, and never fetches or probes the destination. Stored destinations are revalidated before
  every redirect; a tampered or invalid stored URL returns `404` and is never sent as a redirect.
- Duplicate destination URLs are allowed and each link receives its own short code.

### Redirects and click tracking

- Redirection is public and case-sensitive. Unknown or malformed codes return `404`, non-safe
  HTTP methods return `405`, and query parameters such as `next` are ignored.
- Successful redirects use `302 Found` with `Cache-Control: no-store`, applied through an
  explicit `HttpResponseRedirect`.
- A successful `GET` redirect records a `Click` and increments `ShortURL.click_count` with an
  `F()` expression inside one transaction, so concurrent visits cannot lose updates. `HEAD`
  returns the same redirect headers without recording a click. `404` responses, invalid stored
  destinations, and rejected methods never increment the count.
- The link library displays the stored click count. Deleting a link cascades its click records.

### Link management, ownership, and CSRF

- The list, create, edit, and delete views require login. Anonymous requests redirect to login
  and return to the requested shortener page through the shared safe `next` handling.
- `ShortURLForm` exposes only `destination_url`. The owner of a new link always comes from the
  authenticated session, and posted `owner`, `short_code`, `click_count`, or `created_at` values
  are ignored.
- Editing changes only the destination. The short code, owner, click count, and creation time
  stay intact, while `updated_at` advances. Successful creation and editing flash a confirmation
  and redirect to `/links/`.
- The library lists only the signed-in user's links. Edit and delete use owner-scoped querysets,
  so requesting another user's link returns `404`.
- Deletion uses a GET confirmation page and performs the delete only on POST with a valid CSRF
  token. Non-GET/POST methods return `405`, and deleting a link cascades its click records.
- All POST forms include `{% csrf_token %}`, and user-controlled destinations are autoescaped in
  the library, edit, and delete templates.
- `ShortURL` is registered in Django admin with code, owner, destination, click count, and
  search/filter controls; click count and timestamps are read-only. `Click` is registered as
  read-only: admin users cannot add, change, or delete click records.

## Development Checks

Run the standard verification commands from the project root with the virtual environment
activated:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
pytest -q
ruff check .
ruff format --check .
```

`makemigrations --check --dry-run` reports no changes: Phase III's schema is captured in
`apps/shortener/migrations/0001_initial.py` through
`0003_shorturl_click_count_click.py`. Alongside Django's built-in admin, auth, contenttypes,
and sessions tables, the migrated schema contains `shortener_shorturl` and `shortener_click`.
The current test suite contains 379 tests, including 212 shortener tests. Tests use a fast
password hasher through `conftest.py` so auth tests stay quick; a dedicated test restores the
production hasher list and verifies PBKDF2 hashing.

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

## Phase III Implementation Summary

- `ShortURL` and `Click` models with three migrations, a collision-safe seven-character Base62
  generator, and Django admin registrations with read-only click records.
- Strict HTTP/HTTPS-only destination URL validation with bounded length, credential rejection,
  unsafe-character rejection, and no outbound requests to destinations.
- Public `302` redirects with `Cache-Control: no-store`, case-sensitive code lookup, safe-method
  enforcement, and revalidation of stored destinations.
- Atomic click tracking that records each `GET` redirect, increments `click_count` with `F()`,
  and leaves `HEAD`, failed, and rejected requests uncounted.
- Owner-scoped link library, creation, destination editing, and CSRF-protected POST deletion
  with `404` isolation for other users' links and cascading click deletion.
- Integrated navigation, landing page, profile actions, copy-to-clipboard buttons, and
  responsive UI states. Link shortening and click counts are presented as live; detailed
  analytics remain clearly marked for Phase IV.
- 379 automated pytest tests (up from 165 at the end of Phase II), including 212 shortener
  tests covering models, validation, redirects, click tracking, management, ownership, CSRF,
  admin, and UI integration.
- Ruff linting and formatting checks passing.
