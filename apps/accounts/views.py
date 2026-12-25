"""Authentication and guest-claim views for LinkForge accounts."""

import math
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import REDIRECT_FIELD_NAME, login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render, resolve_url
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import FormView, TemplateView

from apps.shortener.models import ShortURL

from .claims import (
    ClaimExpiredError,
    ClaimUnavailableError,
    claim_guest_links,
    get_pending_guest_claim,
)
from .forms import LoginForm, RegistrationForm
from .guest import clear_guest_session
from .throttling import account_key_hash, consume_limits, guest_claim_rules

# Account pages must never be used as ``next`` targets, otherwise a signed-in
# user could be bounced between auth pages in a redirect loop.
AUTH_REDIRECT_URL_NAMES = (
    "accounts:login",
    "accounts:register",
    "accounts:logout",
    "accounts:claim",
)


def get_safe_next_url(request, fallback=""):
    """Return a validated, same-origin ``next`` target or ``fallback``.

    External hosts, protocol-relative URLs, non-HTTP schemes, malformed values,
    and account pages that would cause redirect loops are all discarded.
    """
    candidate = (
        request.POST.get(REDIRECT_FIELD_NAME) or request.GET.get(REDIRECT_FIELD_NAME) or ""
    ).strip()
    if not candidate:
        return fallback

    # Reject control characters (CR/LF, tabs, NUL, etc.) that URL parsers may
    # silently strip or that could enable header injection.
    if not candidate.isprintable():
        return fallback

    if not url_has_allowed_host_and_scheme(
        url=candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return fallback

    blocked_paths = {reverse(name) for name in AUTH_REDIRECT_URL_NAMES}
    if urlsplit(candidate).path in blocked_paths:
        return fallback

    return candidate


def get_post_auth_success_url(request):
    """Choose the post-login/register destination.

    A valid guest session with pending links always routes through the claim
    confirmation first. A safe explicit ``next`` is preserved as a query
    parameter so claiming or choosing "Not now" can continue there.
    """
    safe_next = get_safe_next_url(request)
    if get_pending_guest_claim(request) is not None:
        claim_url = reverse("accounts:claim")
        if safe_next:
            return f"{claim_url}?{urlencode({'next': safe_next})}"
        return claim_url
    return safe_next or resolve_url(settings.LOGIN_REDIRECT_URL)


def _claim_rate_limit_message(decision):
    retry_minutes = max(1, math.ceil(decision.retry_after / 60))
    minute_word = "minute" if retry_minutes == 1 else "minutes"
    return (
        "You're claiming links too quickly. "
        f"Please try again in about {retry_minutes} {minute_word}."
    )


class RegisterView(FormView):
    """Register a new account and sign the new user in immediately."""

    template_name = "accounts/register.html"
    form_class = RegistrationForm

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self.get_success_url())
        return super().dispatch(request, *args, **kwargs)

    def get_default_redirect_url(self):
        return resolve_url(settings.LOGIN_REDIRECT_URL)

    def get_success_url(self):
        return get_post_auth_success_url(self.request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["next"] = get_safe_next_url(self.request)
        return context

    def form_valid(self, form):
        user = form.save()
        login(self.request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
        messages.success(
            self.request,
            f"Welcome to LinkForge, {user.username}! Your account is ready.",
        )
        return redirect(self.get_success_url())


class LoginView(auth_views.LoginView):
    """Sign an existing user in, honoring only safe ``next`` destinations."""

    template_name = "accounts/login.html"
    form_class = LoginForm
    redirect_authenticated_user = True

    def get_redirect_url(self, request=None):
        # Drop unsafe targets and account pages to prevent open redirects and loops.
        return get_safe_next_url(request or self.request)

    def get_success_url(self):
        return get_post_auth_success_url(self.request)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Welcome back, {form.get_user().username}!")
        return response


class LogoutView(auth_views.LogoutView):
    """Sign out via POST, flush the session and guest token, and return home."""

    def get_success_url(self):
        return resolve_url(settings.LOGOUT_REDIRECT_URL)

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, "You have been logged out successfully.")
        return response


class ClaimGuestLinksView(LoginRequiredMixin, TemplateView):
    """Confirm and transfer pending guest links into the signed-in account."""

    template_name = "accounts/claim.html"
    http_method_names = ["get", "post", "head", "options"]

    def get_safe_target(self):
        """Return the validated ``next`` target without a default fallback."""
        return get_safe_next_url(self.request)

    def get_redirect_target(self):
        return self.get_safe_target() or resolve_url(settings.LOGIN_REDIRECT_URL)

    def is_skip_request(self):
        values = (
            self.request.POST.get("action", ""),
            self.request.POST.get("decision", ""),
            self.request.POST.get("choice", ""),
        )
        skip_values = {"skip", "not-now", "not_now", "later", "decline", "cancel"}
        return any(value.strip().lower() in skip_values for value in values)

    def render_claim(self, pending, *, claim_error="", status=None):
        pending_links = list(
            ShortURL.objects.filter(owner_id=pending.profile.user_id).order_by("-created_at", "-pk")
        )
        context = self.get_context_data(
            pending_links=pending_links,
            pending_link_count=len(pending_links),
            total_pending_clicks=sum(link.click_count for link in pending_links),
            next=self.get_safe_target(),
            skip_url=self.get_redirect_target(),
            claim_error=claim_error,
        )
        response = self.render_to_response(context)
        if status is not None:
            response.status_code = status
        return response

    def get(self, request, *args, **kwargs):
        pending = get_pending_guest_claim(request)
        if pending is None:
            return redirect(self.get_redirect_target())
        return self.render_claim(pending)

    def post(self, request, *args, **kwargs):
        if self.is_skip_request():
            return redirect(self.get_redirect_target())

        pending = get_pending_guest_claim(request)
        if pending is None:
            return redirect(self.get_redirect_target())

        decision = consume_limits(guest_claim_rules(account_key_hash(request.user)))
        if not decision.allowed:
            response = self.render_claim(
                pending,
                claim_error=_claim_rate_limit_message(decision),
                status=429,
            )
            if decision.retry_after:
                response["Retry-After"] = str(decision.retry_after)
            return response

        try:
            claimed_count = claim_guest_links(
                user=request.user,
                profile_id=pending.profile.pk,
            )
        except ClaimExpiredError:
            clear_guest_session(request)
            messages.info(
                request,
                "That guest session has expired. Its links can no longer be claimed "
                "from this browser.",
            )
            return redirect(self.get_redirect_target())
        except ClaimUnavailableError:
            clear_guest_session(request)
            messages.info(request, "There are no guest links waiting to be claimed.")
            return redirect(self.get_redirect_target())

        clear_guest_session(request)
        noun = "link" if claimed_count == 1 else "links"
        messages.success(request, f"Claimed {claimed_count} guest {noun} to your account.")
        return redirect(self.get_redirect_target())


@login_required
def profile(request):
    """Show only the signed-in user's own account details."""
    return render(request, "accounts/profile.html")
