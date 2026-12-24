# LinkForge

LinkForge is a professional, portfolio-quality Django full-stack URL shortener. It turns long,
messy URLs into clean, memorable links with user accounts, owner-scoped link management,
reliable redirects, automatic click tracking, and a private dashboard with date-filtered
analytics.

> **Current status:** Phase V — Accessibility, Resilience, and UI Polish. Registration, login,
> logout, account profiles, short-link creation and management, public redirects, click tracking,
> a protected link library, a personal dashboard, date-filtered analytics with Chart.js
> visualizations and accessible fallbacks, and individual link analytics are live. Phase V adds
> branded error pages, accessible form error summaries and field associations, stronger focus and
> typography contrast, clearer copy/submit/flash feedback, and shared form/dashboard helpers with
> regression coverage.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.14 |
| Web framework | Django 6.1.4 |
| Database | SQLite |
| Templates | Django Templates |
| Frontend | HTML5, CSS3, JavaScript, Bootstrap 5.3.9 (CDN), Chart.js 4.6.4 (CDN), Plus Jakarta Sans |
| Configuration | python-dotenv 1.2.4 |
| Testing | pytest 9.2.0, pytest-django 4.14.0 |
| Linting & formatting | Ruff 0.17.8 |

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| I | Project foundation, environment configuration, landing page | Complete |
| II | Authentication and user accounts (`apps.accounts`) | Complete |
| III | URL shortening and click tracking (`apps.shortener`) | Complete |
| IV | Dashboard and analytics (`apps.dashboard`) | Complete |
| V | Accessibility, error pages, and UI polish | Complete |

`apps.shortener` implements short links, destination validation, public redirects,
owner-scoped link management, click tracking, admin integration, and three migrations.
`apps.dashboard` implements lifetime dashboard totals, date-filtered analytics, Chart.js
visualizations with accessible server-rendered fallbacks, and per-link analytics using ORM
aggregation over `ShortURL` and `Click`; it adds no models, migrations, or database indexes.
`accounts` uses Django's built-in authentication system and built-in `User` model, so no custom
user model is required.

Phase V adds branded 400, 403, 403 (CSRF), 404, and 500 pages and consistent UI states across
templates, shared form-validation and dashboard partial helpers, accessibility improvements, and
proactive feedback for copy and submit interactions. It adds no runtime dependencies, models,
migrations, or database indexes.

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
  - `LOGIN_REDIRECT_URL = "/dashboard/"` (successful login and registration land on the dashboard)
  - `LOGOUT_REDIRECT_URL = "/"` (logout always returns to the landing page)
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
│   ├── forms.py           # Shared Bootstrap form validation mixin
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
│   └── dashboard/         # Dashboard and analytics
│       ├── admin.py
│       ├── analytics.py
│       ├── apps.py
│       ├── models.py
│       ├── tests.py
│       ├── urls.py
│       ├── views.py
│       └── migrations/__init__.py
├── templates/
│   ├── base.html
│   ├── home.html
│   ├── 400.html
│   ├── 403.html
│   ├── 403_csrf.html
│   ├── 404.html
│   ├── 500.html
│   ├── partials/
│   │   ├── _error_page.html
│   │   ├── _form_errors.html
│   │   └── _icons.html
│   ├── accounts/
│   │   ├── login.html
│   │   ├── profile.html
│   │   └── register.html
│   ├── dashboard/
│   │   ├── analytics.html
│   │   ├── link_analytics.html
│   │   ├── overview.html
│   │   └── partials/
│   │       ├── _chart_scripts.html
│   │       ├── _date_range_filter.html
│   │       └── _trend_panel.html
│   └── shortener/
│       ├── link_confirm_delete.html
│       ├── link_form.html
│       └── link_list.html
├── static/
│   ├── css/
│   │   └── style.css
│   ├── js/
│   │   ├── dashboard.js
│   │   └── main.js
│   └── images/
│       └── logo-mark.svg
└── tests/
    ├── __init__.py
    ├── test_accessibility.py
    ├── test_error_pages.py
    ├── test_home.py
    ├── test_settings.py
    └── test_ui_regressions.py
```

Local-only files created during setup (`.env`, `.venv/`, `db.sqlite3`, `staticfiles/`, and tool
caches) are ignored by Git.

## Landing Page

The landing page uses Django Templates, Bootstrap 5, and custom CSS to present LinkForge on top
of the shared authentication-aware layout:

- Sticky, responsive navigation shared by every page. Visitors see Home, Login, and Register;
  signed-in users see Home, Dashboard, Links, their username (linking to their account), and a
  Logout button. The Dashboard entry highlights on the overview, analytics overview, and link
  analytics pages, while Links highlights on the link library, creation, edit, and delete pages.
  Active links are highlighted with `aria-current="page"`.
- Hero section explaining URL shortening, with working registration and login CTAs for
  visitors, or "Shorten a URL" and "View your links" CTAs for signed-in users.
- A product preview illustration showing a long URL becoming a seven-character short link with
  fast redirects and click tracking.
- Feature cards and a three-step "How it works" section describing short-link creation,
  management, click counts, and dashboard click trends.
- A closing call-to-action panel with registration and login links for visitors, or link
  creation, "Open dashboard", and library actions when signed in. Copy states that link
  shortening, click counts, and the analytics dashboard are live.
- Responsive footer with auth-aware links (including Dashboard when signed in) and a "What's
  live" list mentioning dashboard and click analytics, plus mobile navigation.

The link library includes a "View analytics" header action, an Analytics action per link, and
copy-to-clipboard buttons that use the Clipboard API with a focus-restoring fallback and show
"Copied" or "Copy failed" feedback both visibly and through a dedicated polite live region. The
UI respects reduced-motion preferences, includes a skip link, provides strong visible focus
styles, and annotates pending form submissions with loading states and double-submit guards.
Placement of the hero illustration and cards adapts across desktop, tablet, and mobile
breakpoints.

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
  always hashed, and the new user is signed in automatically and sent to `/dashboard/`.
- **Login** uses Django's session authentication. Failed logins show the same generic message
  whether or not the username exists, inactive accounts are rejected, and already signed-in
  visitors are redirected away from the login and registration pages. Successful login and
  registration land on `/dashboard/` unless a safe `next` target was supplied.
- **Logout** is a POST form in the navigation protected by `{% csrf_token %}`. Django's logout
  flushes the session, and the user is always redirected to `/`; `next` parameters are ignored.
- **Profile** is protected with `@login_required` and renders only the signed-in user's own
  username, email address, join date, and status. There is no lookup by user ID or query
  parameter, so other accounts cannot be viewed.
- **Flash messages** confirm registration, login, and logout and are rendered in `base.html`
  with status or alert roles, atomic screen-reader announcements, and a labeled dismiss control.

### Security measures

- Built-in `User` model, session authentication, and built-in password hashing (PBKDF2);
  no custom user model and no auth-specific migrations.
- All POST forms include CSRF tokens, and logout rejects `GET` with `405 Method Not Allowed`.
- A shared `get_safe_next_url()` helper validates `next` values with
  `url_has_allowed_host_and_scheme()` against the current host, rejects external hosts,
  protocol-relative URLs, non-HTTP schemes, control characters, and account/auth pages that
  could cause redirect loops, and otherwise falls back to the default post-login destination
  (`/dashboard/`) while logout always returns to `/`.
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

## Dashboard and Analytics (Phase IV)

Phase IV adds a private dashboard in `apps.dashboard` built on the existing `ShortURL` and
`Click` data. It introduces no new models, migrations, or database indexes.

| URL | Name | Access | Purpose |
| --- | --- | --- | --- |
| `/dashboard/` | `dashboard:overview` | Signed in | Personal lifetime totals and recently shortened links |
| `/dashboard/analytics/` | `dashboard:analytics` | Signed in | Date-filtered analytics across your links |
| `/dashboard/links/<int:pk>/` | `dashboard:link-detail` | Signed in, owner only | Date-filtered analytics for one link |

### Access control and querying

- Every dashboard view requires login; anonymous requests redirect to login with a safe `next`
  back to the requested dashboard page. Links are always filtered by `request.user`, and
  requesting a link owned by another user (or a missing link) returns `404`.
- The views are read-only (`GET`/`HEAD`); unsafe HTTP methods return `405 Method Not Allowed`.
- Metrics use ORM aggregation (`Count`, `Sum`, filtered aggregates, and `TruncDate`/`TruncMonth`)
  with a constant number of queries per page and no per-link N+1 queries.
- Chart payloads are embedded with `json_script`, and user-controlled destinations and codes
  remain autoescaped. Templates never mark untrusted data as safe.

### Personal dashboard overview

- Shows the signed-in user's lifetime totals: number of shortened URLs, total clicks from the
  stored `ShortURL.click_count`, and average clicks per link displayed to one decimal place. The
  average includes links with zero clicks, and an empty library shows `0.0` instead of dividing
  by zero.
- Lists the five most recently created links with creation date and lifetime click total, and
  offers actions to open analytics, shorten a URL, or view the link library.
- Provides a dedicated empty state when no links exist.

### Date ranges and timezone handling

- Presets are `7d`, `30d`, `90d`, and `all` (`?range=7d`, `?range=30d`, `?range=90d`, `?range=all`),
  with inclusive day boundaries ending on today in the active Django timezone (`Asia/Dhaka`). The
  default is the last 30 days.
- A custom range uses `start` and `end` (`YYYY-MM-DD`) query parameters. Both are required, the
  start must be on or before the end, the end cannot be in the future, and the inclusive span is
  capped at 366 days. A valid custom range takes precedence over `range`.
- Partial, malformed, reversed, future, unknown, or excessive ranges fall back to the last 30 days
  and display a clear inline notice; invalid raw input is not echoed back into the page.
- All boundaries are converted from local midnight in the active timezone, so clicks are grouped
  by local calendar day. Presets and custom ranges use daily buckets; `all` starts from the
  earliest click for the user's links (or today when there are no clicks) and switches to monthly
  buckets when the span exceeds 90 days. Buckets are zero-filled.

### Analytics overview

- Summarizes the selected range with clicks in range (from `Click` rows), links with at least one
  click in range, and the top link, alongside an empty state when no clicks fall in the range or
  the library is empty.
- Renders a zero-filled click trend and a click distribution of the top five clicked links plus
  an "Other links" bucket when more than five links were clicked. Ties are ordered by oldest link
  first. An accessible text summary and a data table accompany each chart.
- Displays a top-links table with range clicks and lifetime totals, plus empty-state actions to
  widen the range or view all-time analytics.

### Individual link analytics

- Shows the short code, destination, and creation date for one owned link, with range filtering
  and the same presets, custom-range validation, and fallback notices as the analytics overview.
- Combines hybrid data sources: clicks in range come from `Click` rows, while lifetime clicks come
  from the stored `ShortURL.click_count`. The peak card reflects the busiest day or month for the
  selected range (earliest period on ties).
- Renders a zero-filled trend chart with the same accessible summary/table fallback, and lists up
  to 10 recent clicks in the range, newest first, with timestamps shown in the active timezone.
  Empty states distinguish "no clicks in this range" (with an all-time shortcut) from "no clicks
  recorded yet".
- The link library includes an Analytics action for each owned link and a header link to the
  analytics overview.

### Chart.js visualization and fallbacks

- Chart.js 4.6.4 is pinned to jsDelivr with a verified `sha384` SRI hash and
  `crossorigin="anonymous"`. It is loaded only on the analytics overview and link analytics pages
  through `dashboard/partials/_chart_scripts.html`.
- `static/js/dashboard.js` defensively validates JSON payloads and the `Chart` constructor, hides
  the canvas and reveals a server-rendered fallback message if Chart.js is unavailable or a
  payload is invalid or empty, and disables animation when `prefers-reduced-motion: reduce` is
  set.
- The canvas elements include accessible labels and descriptions; the server-rendered text
  summaries and data tables remain usable without JavaScript. When there are no clicks in the
  range, chart canvases and payloads are omitted entirely.

### Metrics scope and limitations

- Dashboard metrics reflect only successful `GET` redirects already recorded by LinkForge. No new
  tracking data is collected and no metrics are estimated or invented. There are no unique-visitor,
  referrer, device, geography, bounce, or conversion metrics, and clicks are not filtered for bots
  or self-visits.
- Lifetime totals read `ShortURL.click_count`, while date-filtered analytics read `Click` rows;
  `record_click()` keeps them in sync for normal redirects. Analytics are computed on request and
  are not cached or updated in real time beyond new redirects.

## Accessibility, Resilience, and UI Polish (Phase V)

Phase V improves accessibility, error handling, and interaction feedback across the existing
pages without changing routes, data models, or runtime dependencies.

### Branded error pages

- Custom `400.html`, `403.html`, `403_csrf.html`, `404.html`, and `500.html` templates extend
  `base.html` and share `templates/partials/_error_page.html`, so error responses keep the
  LinkForge layout, navigation, and return-home actions.
- Each page shows a plain-language title, next step, and trust note without exposing exception
  messages, tracebacks, request details, submitted values, or other internal information when
  `DEBUG=False`.
- The 403 CSRF failure page explains that the form or security token could not be verified and
  offers a safe way back without reflecting request data.

### Accessible forms and feedback

- `BootstrapFormMixin` in `apps/forms.py` marks only fields with field-level errors using
  Bootstrap's `is-invalid` class and `aria-invalid="true"`; non-field-only errors leave individual
  controls unmarked.
- `templates/partials/_form_errors.html` renders one focusable error summary (`#error-summary`,
  `role="alert"`, `tabindex="-1"`) above each invalid form. Field errors are listed as in-page
  links to the corresponding controls, while non-field errors are shown without echoing passwords
  or other sensitive submitted values.
- Templates associate help text and field errors through `aria-describedby`, and per-field error
  containers no longer duplicate live-region announcements. `static/js/main.js` moves focus to the
  error summary after a failed submission so keyboard and screen-reader users hear it immediately.
- Templates avoid positive `tabindex` values, inline event handlers, and `target="_blank"`, and
  decorative SVG icons are hidden from assistive technology with `aria-hidden="true"`.
- Success and informational flash messages use `role="status"` while error flashes use
  `role="alert"`, both with `aria-atomic="true"` and a labeled dismiss button. A single visually
  hidden `#status-announcer` polite live region on every page reports copy results and pending
  submissions.

### Focus, contrast, and typography

- Global `:focus-visible` styles use a solid 3px indigo outline with a 3px offset, with
  higher-specificity outlines for buttons, close buttons, form controls, navigation links, the
  navbar brand, and the navbar toggler.
- Focus outlines switch to white on the dark call-to-action panel and to dark red on danger
  buttons. Form controls use stronger indigo focus borders and shadows, and invalid controls use a
  dark red border, shadow, and outline instead of low-contrast Bootstrap red.
- Authentication placeholders, call-to-action notes, light eyebrows, and secondary link metadata
  use darker, higher-contrast colors. Typography is raised so no CSS font size falls below
  `0.75rem` (12px).

### Copy, submit, and motion feedback

- Copy buttons keep an accessible label naming the short link, show visible "Copied" or
  "Copy failed" feedback, announce results in the status region, update and restore `aria-label`,
  and restore keyboard focus after the clipboard fallback runs.
- Form submissions show pending labels and a spinner, set `aria-busy` on the form, disable submit
  controls to prevent duplicate submissions, and reset when the page is restored from the browser
  back-forward cache. `prefers-reduced-motion` disables the spinner animation.
- Shared dashboard partials (`_date_range_filter.html` and `_trend_panel.html`) keep date-range
  controls, custom-range forms, trend summaries, and charts consistent between the analytics
  overview and link analytics.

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

`makemigrations --check --dry-run` reports no changes: Phase V adds no models or migrations, so
the schema remains captured in `apps/shortener/migrations/0001_initial.py` through
`0003_shorturl_click_count_click.py`. Alongside Django's built-in admin, auth, contenttypes,
and sessions tables, the migrated schema contains `shortener_shorturl` and `shortener_click`.
The current test suite contains 563 tests: 124 dashboard tests, 212 shortener tests, 156 accounts
tests, 27 UI regression tests, 21 accessibility tests, 12 error-page tests, 8 landing-page tests,
and 3 settings tests. Tests use a fast password hasher through `conftest.py` so auth tests stay
quick; a dedicated test restores the production hasher list and verifies PBKDF2 hashing.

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
  responsive UI states. Link shortening and click counts were presented as live; detailed
  analytics were clearly marked for Phase IV.
- 379 automated pytest tests (up from 165 at the end of Phase II), including 212 shortener
  tests covering models, validation, redirects, click tracking, management, ownership, CSRF,
  admin, and UI integration.
- Ruff linting and formatting checks passing.

## Phase IV Implementation Summary

- Personal `/dashboard/` overview with lifetime link and click totals from `ShortURL.click_count`,
  an average clicks-per-link metric that includes zero-click links and renders one decimal place,
  the five newest links, and an empty state.
- Date-filtered `/dashboard/analytics/` overview with `7d`, `30d`, `90d`, and `all` presets,
  validated inclusive custom ranges capped at 366 days, inline fallback notices for invalid
  ranges, timezone-aware local-day boundaries, zero-filled daily or monthly buckets, top-five
  links with an "Other links" bucket, and constant-query ORM aggregation.
- Individual `/dashboard/links/<int:pk>/` analytics with owner-only `404` isolation, hybrid
  lifetime and range metrics, peak day or month, a trend chart, and up to 10 recent clicks shown
  in the active timezone.
- Chart.js 4.6.4 pinned to jsDelivr with SRI and `crossorigin`, loaded only on analytics pages;
  accessible server-rendered summaries and data tables, defensive `static/js/dashboard.js`
  fallbacks, `json_script` payloads, and `prefers-reduced-motion` support.
- Dashboard navigation entry and active states, live analytics copy and calls to action across
  the landing page, profile, dashboard overview, and link library, and login/registration
  redirects to `/dashboard/` while logout still returns to `/`.
- No new models, migrations, or database indexes; 503 automated pytest tests (up from 379 at the
  end of Phase III), including 124 dashboard tests covering overview metrics, date-range
  validation, timezone boundaries, ownership isolation, query counts, charts, and fallbacks.
- Ruff linting and formatting checks passing.

## Phase V Implementation Summary

- Branded 400, 403, 403 (CSRF), 404, and 500 pages sharing one accessible error-page partial,
  with plain-language copy, safe actions, and no internal detail leakage under `DEBUG=False`.
- Focusable form error summaries with field links, associated help text and error descriptions,
  conditional `aria-invalid`/`is-invalid` states, and a shared `BootstrapFormMixin` plus shared
  dashboard date-range and trend partials to remove duplicated template and validation logic.
- Higher-contrast focus outlines, form states, placeholders, secondary text, and typography with
  no CSS font size below `0.75rem`; reduced-motion support covers pending-button animation.
- Accessible flash roles, per-link copy labels, visible and announced "Copied"/"Copy failed"
  feedback with focus restoration, and pending submit labels with duplicate-submit guards.
- No new dependencies, models, migrations, or database indexes; 563 automated pytest tests
  (up from 503 at the end of Phase IV), including 27 UI regression tests, 21 rendered-accessibility
  tests, and 12 error-page tests.
- Ruff linting and formatting checks passing. Responsive behavior was verified through templates,
  CSS, and automated tests rather than a browser automation tool; no browser automation suite is
  included in the project.
