"""Authentication views for LinkForge accounts."""

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import REDIRECT_FIELD_NAME, login
from django.shortcuts import redirect, resolve_url
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import FormView

from .forms import RegistrationForm

# Account pages must never be used as ``next`` targets, otherwise a signed-in
# user could be bounced between auth pages in a redirect loop.
AUTH_REDIRECT_URL_NAMES = ("accounts:register",)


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
