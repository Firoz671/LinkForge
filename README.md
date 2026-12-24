# LinkForge

**Short links, clear analytics, and secure sharing.**

[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Django 6.1.4](https://img.shields.io/badge/Django-6.1.4-092E20?style=flat-square&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Bootstrap 5.3.9](https://img.shields.io/badge/Bootstrap-5.3.9-7952B3?style=flat-square&logo=bootstrap&logoColor=white)](https://getbootstrap.com/)

LinkForge is a full-stack URL shortening platform where users create an account, manage short
links, and track clicks through a private analytics dashboard.

## Preview

A live demo and screenshots are not currently available. Follow the setup steps below to run
LinkForge locally.

## Features

- **Accounts:** Register, log in, log out, and view your profile.
- **Short links:** Create, edit, and delete links, with access limited to your own links.
- **Redirects:** Unique seven-character short codes redirect visitors automatically.
- **Click tracking:** Each successful `GET` redirect is recorded and counted.
- **Dashboard:** View lifetime totals and recent links on your personal dashboard.
- **Analytics:** Filter by date presets or custom ranges, view click charts, and inspect
  analytics for individual links.
- **Accessible UI:** Responsive pages with keyboard focus styles, form error summaries, live
  feedback, and branded error pages.
- **Security:** Django authentication, CSRF protection, owner-scoped permissions, and strict
  destination URL validation.

## Tech Stack

- **Backend:** Python 3.14, Django 6.1.4
- **Database:** SQLite
- **Frontend:** Django Templates, Bootstrap 5.3.9, Chart.js 4.6.4, vanilla JavaScript
- **Configuration:** python-dotenv 1.2.4
- **Testing and linting:** pytest 9.2.0, pytest-django 4.14.0, Ruff 0.17.8

## Getting Started

### Prerequisites

- Python 3.14
- Git

### Setup (Windows PowerShell)

1. Clone the repository and move into the project folder:

   ```powershell
   git clone https://github.com/Firoz671/LinkForge.git
   cd LinkForge
   ```

2. Create and activate a virtual environment:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Configure environment variables by copying `.env.example` to `.env` and setting a unique
   `SECRET_KEY`:

   ```powershell
   Copy-Item .env.example .env
   python -c "import secrets; print(secrets.token_urlsafe(50))"
   ```

   Paste the generated value into `.env` as `SECRET_KEY`. The example `DEBUG` and
   `ALLOWED_HOSTS` values work for local development.

5. Apply migrations and start the development server:

   ```powershell
   python manage.py migrate
   python manage.py runserver
   ```

   Open <http://127.0.0.1:8000/> in your browser.

## Project Structure

```text
LinkForge/
├── apps/
│   ├── accounts/      # Registration, login, logout, and profiles
│   ├── dashboard/     # Dashboard overview and analytics
│   ├── shortener/     # Link management, redirects, and click tracking
│   └── forms.py       # Shared form validation mixin
├── config/            # Django settings and root URL configuration
├── static/            # Custom CSS, JavaScript, and logo
├── templates/         # Pages, shared partials, and error pages
├── tests/             # Cross-app accessibility and UI tests
├── .env.example       # Environment variable template
├── manage.py
├── pyproject.toml     # Pytest and Ruff configuration
├── requirements.txt
└── requirements-dev.txt
```

## Testing

Install the development dependencies, then run the checks from the project root:

```powershell
python -m pip install -r requirements-dev.txt
python manage.py check
pytest -q
ruff check .
ruff format --check .
```

The current test suite contains **563 tests**.

## Future Improvements

These ideas are planned and are **not implemented** yet:

- Email verification and password reset.
- Custom domains and branded short links.
- QR code generation for short links.
- Team workspaces with shared link access.
- Production deployment and monitoring setup.

## License

No license file is currently included in this repository. Please contact the repository owner
before reusing the code.
