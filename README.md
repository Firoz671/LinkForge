# LinkForge

**Short links, clear analytics, and secure sharing.**

[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Django 6.1.4](https://img.shields.io/badge/Django-6.1.4-092E20?style=flat-square&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Bootstrap 5.3.9](https://img.shields.io/badge/Bootstrap-5.3.9-7952B3?style=flat-square&logo=bootstrap&logoColor=white)](https://getbootstrap.com/)

LinkForge is a full-stack URL shortening platform with a guest-first workflow. Visitors can
shorten and manage links immediately without creating an account, then sign in or register to
claim those links into a permanent account without losing short codes or click history.

## Preview

A live demo and screenshots are not currently available. Follow the setup steps below to run
LinkForge locally.

## Features

- **Guest-first shortening:** Paste a URL on the homepage and get a short link immediately,
  with no registration required.
- **Guest library and analytics:** Guests can list, edit, delete, and inspect analytics for
  links in their current browser session.
- **Verified link claiming:** Creating an account or logging in lets guests review pending links
  and explicitly claim them in one step.
- **Accounts:** Register, log in, log out, and view your profile.
- **Short links:** Create, edit, and delete links, with access limited to the resolved owner.
- **Redirects:** Unique seven-character short codes redirect visitors automatically.
- **Click tracking:** Each successful `GET` redirect is recorded and counted.
- **Dashboard:** Signed-in users get lifetime totals, recent links, and date-filtered analytics.
- **Accessible UI:** Responsive pages with keyboard focus styles, form error summaries, live
  feedback, and branded error pages.
- **Security:** Django authentication, CSRF protection, owner-scoped permissions, hashed guest
  tokens, abuse-prevention rate limits, and strict destination URL validation.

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
   `ALLOWED_HOSTS` values work for local development. Optional guest-mode, proxy, and cookie
   settings are documented in `.env.example` and in [Configuration](#configuration).

5. Apply migrations and start the development server:

   ```powershell
   python manage.py migrate
   python manage.py runserver
   ```

   Open <http://127.0.0.1:8000/> in your browser. You can create a short link immediately from
   the homepage; no account is required.

## Guest Mode

### Ownership and privacy model

- A guest's first short link creates two records in one transaction: an inactive Django shadow
  `User` (`is_active=False`, unusable password, internal `guest_` username) and a `GuestProfile`
  linked one-to-one to it (`token_hash`, timestamps, indexed expiry).
- The raw guest token is generated with `secrets.token_urlsafe(32)` and stored only in the
  server-side Django session under `guest_token`. The database stores only its SHA-256 hash.
- Raw guest tokens never appear in URLs, rendered HTML, hidden form fields, logs, messages,
  analytics output, admin pages, or the browser session cookie itself. The cookie only carries
  Django's opaque session key.
- `ShortURL.owner` remains a required foreign key. Guest-owned links point at the guest shadow
  user, so link ownership, click counts, and analytics stay scoped exactly like registered
  ownership.
- Authenticated requests always resolve to the signed-in account and never fall back to a guest
  identity. Anonymous requests resolve to the active guest profile bound to their session.
- Every guest list, edit, delete, and analytics query is scoped to the resolved owner. Foreign
  link IDs return 404. Redirects remain public and work for any live short code.
- Guest management surfaces are `/`, `/links/new/`, `/links/`, `/links/<pk>/edit/`, and
  `/links/<pk>/analytics/`. The guest library shows lifetime link and click totals, and guest
  per-link analytics reuse the date filters and charts. `/dashboard/`, `/dashboard/analytics/`,
  and `/dashboard/links/<pk>/` remain login-only.

### Session lifetime, logout, and claiming

- Guest management access uses a sliding 30-day lifetime by default (`GUEST_SESSION_TTL_DAYS`).
  Successful guest library, edit, delete, analytics, and creation activity extends the window.
- When the guest management window expires, the token can no longer manage or claim links.
  Live short links keep redirecting and recording clicks. The cleanup command removes expired
  guest management records.
- Logging out uses a CSRF-protected POST and flushes the session, removing any guest token along
  with the authenticated login state. Links stay live, but guest management in that browser ends.
- Logging in or registering while a valid guest session has links redirects to `/accounts/claim/`
  before continuing to the dashboard or a safe `next` target. A claim banner also links back to
  the claim page from other pages while a pending claim exists.
- **Not now** leaves the pending claim intact without changing ownership while the guest session
  remains active.
- Claiming requires an authenticated user plus an explicit, CSRF-protected POST confirmation on
  the claim page. There is no email verification step; possession of the active browser session
  token and a signed-in account is the verification factor.
- A successful claim transfers all links owned by that guest profile in one transaction. Short
  codes, destinations, creation/update timestamps, click counts, and full click history are
  preserved. The guest profile and empty shadow user are removed and the raw token is cleared
  from the session.
- Claims cannot be replayed, doubled, claimed after expiry, or applied to another account without
  that browser session's guest token. Claim attempts are rate-limited per account hash.

### Rate limits and guest limits

| Action | Default limit | Key |
| --- | --- | --- |
| Guest link creation | 5 per 10 minutes | Hashed guest session token |
| Guest link creation | 20 per hour and 50 per day | Hashed client IP |
| Guest library size | 25 active links | Guest owner |
| Guest edits and deletes | 30 per hour | Hashed guest session token |
| Guest claim attempts | 10 per hour | Hashed signed-in account ID |

- Registered-user actions are not throttled by guest rules.
- Rate-limit keys are HMAC-SHA256 hashes derived from `SECRET_KEY`. Raw tokens, IP addresses,
  and account IDs are not stored in rate-limit buckets.
- Client IP resolution uses `REMOTE_ADDR` by default. `X-Forwarded-For` and related headers are
  ignored unless `TRUSTED_PROXY_COUNT` is explicitly set to the exact number of trusted reverse
  proxies in front of Django.
- Fixed windows are aligned to their window length. Exceeded limits return HTTP 429 with a
  `Retry-After` header where applicable.
- All numeric guest limits are configurable; see [Configuration](#configuration).

### Guest destination restrictions

Both registered and guest links require an explicit `http://` or `https://` URL with a host, no
embedded credentials, no control characters/whitespace/backslashes, no malformed percent escapes,
and at most 2048 characters. Validation never fetches the destination.

Guest links apply stricter public-destination checks on creation and edit. They reject:

- Private, loopback, link-local, reserved, multicast, unspecified, and other non-global IP
  addresses, including IPv4-mapped IPv6 addresses.
- Single-label hostnames (no dot).
- Local/internal hostnames and their subdomains: `localhost`, `local`, `internal`, `home.arpa`,
  `lan`, `localdomain`, and `intranet`.

Guest validation does not perform DNS lookups, so a public hostname that resolves internally is
not detected at validation time. Deploy network-level egress controls if that threat matters for
your environment. Registered-user destination validation is unchanged.

## Operations

### Cleanup command

Guest profiles and rate-limit buckets expire, but rows are retained until an operator runs the
cleanup command. Schedule it periodically (for example with Task Scheduler or cron):

```powershell
python manage.py cleanup_guest_data --dry-run
python manage.py cleanup_guest_data
```

`cleanup_guests` is an alias for the same command. The command:

- Deletes expired `GuestProfile` rows (`expires_at <= now`) so old tokens can never resolve a
  guest identity again.
- Deletes expired `RateLimitBucket` rows (`expires_at <= now`) while keeping active windows.
- Deletes a shadow user only when it came from an expired profile, is an internal guest
  placeholder with no profile, and owns no short links.
- Keeps shadow users that still own links so `ShortURL.owner` stays valid; those users remain
  inert and hidden from Django admin, and their live links and click history are untouched.
- Never deletes live short links or click records in either case.
- Runs its deletions in one database transaction. If any step fails, the whole run rolls back;
  the command is idempotent and safe to rerun.
- Prints only counts and never prints tokens, token hashes, or usernames.

Use `--dry-run` to review counts without changing the database. For production operations, back
up the SQLite database before the first run and after configuration changes.

## Configuration

Environment variables are loaded from `.env` (see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | Required | Django cryptographic secret; also keys HMAC rate-limit hashes |
| `DEBUG` | `False` | Set `True` for local development only |
| `ALLOWED_HOSTS` | Empty | Comma-separated hostnames allowed to serve the app |
| `GUEST_SESSION_TTL_DAYS` | `30` | Sliding guest management lifetime in days |
| `GUEST_CREATE_SESSION_LIMIT` | `5` | Guest creations per 10-minute session window |
| `GUEST_CREATE_IP_HOURLY_LIMIT` | `20` | Guest creations per client IP per hour |
| `GUEST_CREATE_IP_DAILY_LIMIT` | `50` | Guest creations per client IP per day |
| `GUEST_MAX_ACTIVE_LINKS` | `25` | Maximum links in one guest library |
| `GUEST_MUTATION_HOURLY_LIMIT` | `30` | Guest edits/deletes per hour |
| `GUEST_CLAIM_HOURLY_LIMIT` | `10` | Claim attempts per account per hour |
| `TRUSTED_PROXY_COUNT` | `0` | Exact trusted reverse-proxy hops; `0` ignores forwarded headers |
| `SESSION_COOKIE_SECURE` | `False` | Set `True` behind HTTPS in production |
| `CSRF_COOKIE_SECURE` | `False` | Set `True` behind HTTPS in production |

Numeric limits must be positive integers; `TRUSTED_PROXY_COUNT` must be zero or a positive
integer. Invalid values fail settings loading with `ImproperlyConfigured`.

Production checklist:

- Set a unique `SECRET_KEY`, `DEBUG=False`, and real `ALLOWED_HOSTS`.
- Serve over HTTPS and set both `SESSION_COOKIE_SECURE=True` and `CSRF_COOKIE_SECURE=True`.
  The defaults stay `False` so local HTTP development keeps working.
- Set `TRUSTED_PROXY_COUNT` only when every request passes through that exact number of trusted
  proxies; otherwise leave it at `0`.
- Run migrations, schedule `cleanup_guest_data`, and configure backups and monitoring.

## Limitations

- Guest management lives only in the browser's server-side session. Clearing cookies, logging
  out, or using another browser ends access to that guest library, though live short links keep
  redirecting.
- Claiming requires the same browser session that created the links while the guest management
  window is still active. There is no email recovery for an expired or lost guest session.
- Verification relies on session possession plus an authenticated explicit confirmation; there
  is no email-verification step.
- Destination hardening is hostname/IP-literal based and does not resolve DNS, so private DNS
  destinations are not blocked by validation alone.
- Cleanup is a management command, not a built-in scheduler. Schedule it externally.
- Expired shadow users that still own live links must remain in the database because
  `ShortURL.owner` is non-nullable; they are hidden from admin and cannot log in.
- The project uses SQLite and has no background worker; it targets single-deployment local or
  small-scale use.

## Project Structure

```text
LinkForge/
├── apps/
│   ├── accounts/      # Auth, guest identity, claim flow, throttling, cleanup command
│   ├── dashboard/     # Signed-in dashboard overview and analytics
│   ├── shortener/     # Link management, guest library, redirects, click tracking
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
python manage.py makemigrations --check --dry-run
pytest -q
ruff check .
ruff format --check .
```

The current test suite contains **893 tests**.

## Future Improvements

These ideas are planned and are **not implemented** yet:

- Email verification and password reset.
- Built-in scheduling and monitoring for the cleanup command.
- Custom domains and branded short links.
- QR code generation for short links.
- Team workspaces with shared link access.
- Production deployment and monitoring setup.

## License

No license file is currently included in this repository. Please contact the repository owner
before reusing the code.
