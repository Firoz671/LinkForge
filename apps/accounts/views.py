"""Authentication views for LinkForge accounts."""

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import REDIRECT_FIELD_NAME, login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render, resolve_url
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import FormView

from .forms import LoginForm, RegistrationForm

# Account pages must never be used as ``next`` targets, otherwise a signed-in
# user could be bounced between auth pages in a redirect loop.
AUTH_REDIRECT_URL_NAMES = ("accounts:login", "accounts:register", "accounts:logout")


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
        return get_safe_next_url(self.request, fallback=self.get_default_redirect_url())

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

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Welcome back, {form.get_user().username}!")
        return response


class LogoutView(auth_views.LogoutView):
    """Sign out via POST and always return visitors to the public landing page."""

    def get_success_url(self):
        return resolve_url(settings.LOGOUT_REDIRECT_URL)

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, "You have been logged out successfully.")
        return response


@login_required
def profile(request):
    """Show only the signed-in user's own account details."""
    return render(request, "accounts/profile.html")
