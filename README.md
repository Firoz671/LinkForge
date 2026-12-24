# LinkForge

LinkForge is a professional, portfolio-quality Django full-stack URL shortener. It turns long,
messy URLs into clean, memorable links and will grow into a complete link management platform
with accounts, link creation, and click analytics.

> **Current status:** Phase I — Project Foundation. The landing page is live and the Django
> foundation is verified. URL shortening, authentication, and dashboard features are not
> implemented yet; calls to action on the landing page are intentionally disabled placeholders.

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
| II | Authentication (`apps.accounts`) | Planned |
| III | URL shortening (`apps.shortener`) | Planned |
| IV | Dashboard and analytics (`apps.dashboard`) | Planned |

The three applications are registered and intentionally contain only placeholder modules until
their respective phases begin.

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
│   ├── accounts/          # Reserved for Phase II — authentication
│   │   ├── admin.py
│   │   ├── apps.py
│   │   ├── models.py
│   │   ├── tests.py
│   │   ├── views.py
│   │   └── migrations/__init__.py
│   ├── shortener/         # Reserved for Phase III — URL shortening
│   │   └── ...            # Standard Django app modules
│   └── dashboard/         # Reserved for Phase IV — dashboard & analytics
│       └── ...            # Standard Django app modules
├── templates/
│   ├── base.html
│   └── home.html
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

The Phase I landing page uses Django Templates, Bootstrap 5, and custom CSS to present the
LinkForge product vision:

- Sticky, responsive navigation with LinkForge branding and a "Launching soon" indicator.
- Hero section explaining URL shortening, with a disabled placeholder CTA.
- A product preview illustration showing a long URL becoming a short link.
- Feature cards and a three-step "How it works" section.
- A closing call-to-action panel with a disabled placeholder button.
- Responsive footer and mobile navigation.

The UI respects reduced-motion preferences, includes a skip link, and maintains visible focus
styles. Placement of the hero illustration and cards adapts across desktop, tablet, and mobile
breakpoints. No shortening requests or authentication flows are wired up in this phase.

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

`makemigrations` reports no changes in Phase I because `accounts`, `shortener`, and `dashboard`
do not define models yet. The migrated schema contains Django's built-in admin, auth,
contenttypes, and sessions tables.

## Phase I Implementation Summary

- Python 3.14.0 virtual environment with pinned dependencies.
- Django 6.1.4 project (`config`) and three registered apps.
- Environment-driven settings with a fail-fast `SECRET_KEY` check.
- SQLite database and applied built-in migrations.
- Polished, responsive landing page with Bootstrap 5.3.9 via CDN and a custom brand mark.
- Nine automated pytest tests covering routing, templates, content, static file discovery, and
  core settings.
- Ruff linting and formatting checks passing.
