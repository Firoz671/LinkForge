"""Views for the LinkForge URL shortener."""

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_safe
from django.views.generic import (
    CreateView,
    DeleteView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

from apps.accounts.guest import refresh_guest_session
from apps.dashboard.analytics import (
    build_link_analytics_context,
    get_lifetime_link_totals,
)

from .codes import ShortCodeGenerationError
from .forms import GuestShortURLForm, ShortURLForm
from .models import ShortURL
from .services import (
    GuestLimitError,
    create_link_for_request,
    enforce_guest_mutation_limit,
    resolve_link_owner,
)
from .validators import validate_destination_url

logger = logging.getLogger(__name__)


class LinkOwnerRequiredMixin:
    """Require a signed-in user or an active guest session and scope queries."""

    def dispatch(self, request, *args, **kwargs):
        owner = resolve_link_owner(request)
        if owner is None:
            return redirect_to_login(
                request.get_full_path(),
                settings.LOGIN_URL,
                REDIRECT_FIELD_NAME,
            )
        self.link_owner = owner
        response = super().dispatch(request, *args, **kwargs)
        if owner.is_guest and response.status_code < 400:
            refresh_guest_session(request, owner.profile)
        return response

    def get_owner_queryset(self):
        return ShortURL.objects.filter(owner=self.link_owner.user)


class LinkListView(LinkOwnerRequiredMixin, ListView):
    """List only the current owner's shortened links."""

    model = ShortURL
    template_name = "shortener/link_list.html"
    context_object_name = "links"

    def get_queryset(self):
        return self.get_owner_queryset()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.link_owner.is_guest:
            context.update(get_lifetime_link_totals(self.link_owner.user))
        return context


class LinkAnalyticsView(LinkOwnerRequiredMixin, TemplateView):
    """Show owner-scoped, date-filtered analytics for one link."""

    template_name = "dashboard/link_analytics.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        link = get_object_or_404(self.get_owner_queryset(), pk=self.kwargs["pk"])
        context.update(
            build_link_analytics_context(
                link,
                self.request.GET,
                analytics_url=reverse("shortener:analytics", args=[link.pk]),
                guest_analytics=self.link_owner.is_guest,
            )
        )
        return context


class LinkCreationMixin:
    """Share validated link creation behavior across creation entry points."""

    def get_form_class(self):
        if self.request.user.is_authenticated:
            return ShortURLForm
        return GuestShortURLForm

    def form_valid(self, form):
        try:
            self.object = create_link_for_request(self.request, form)
        except GuestLimitError as exc:
            form.add_error(None, exc.message)
            response = self.form_invalid(form)
            response.status_code = 429
            if exc.retry_after:
                response["Retry-After"] = str(exc.retry_after)
            return response
        except ShortCodeGenerationError:
            if self.request.user.is_authenticated:
                logger.warning("Short code generation failed for user %s", self.request.user.pk)
            else:
                logger.warning("Short code generation failed for guest link creation")
            form.add_error(
                None,
                "We couldn't generate a unique short link. Please try again.",
            )
            return self.form_invalid(form)

        short_url = self.request.build_absolute_uri(
            reverse("shortener:redirect", args=[self.object.short_code])
        )
        messages.success(self.request, f"Short link created: {short_url}")
        return redirect("shortener:list")


class HomeView(LinkCreationMixin, FormView):
    """Show the guest-first homepage and create short links inline."""

    template_name = "home.html"
    http_method_names = ["get", "post", "head", "options"]


class LinkCreateView(LinkCreationMixin, CreateView):
    """Create a short link owned by the signed-in user or current guest."""

    model = ShortURL
    template_name = "shortener/link_form.html"


class LinkUpdateView(LinkOwnerRequiredMixin, UpdateView):
    """Edit the destination of a link owned by the signed-in user or guest."""

    model = ShortURL
    template_name = "shortener/link_form.html"

    def get_form_class(self):
        if self.link_owner.is_guest:
            return GuestShortURLForm
        return ShortURLForm

    def get_queryset(self):
        return self.get_owner_queryset()

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.link_owner.is_guest:
            try:
                enforce_guest_mutation_limit(self.link_owner)
            except GuestLimitError as exc:
                form = self.get_form()
                form.add_error(None, exc.message)
                response = self.render_to_response(self.get_context_data(form=form))
                response.status_code = 429
                if exc.retry_after:
                    response["Retry-After"] = str(exc.retry_after)
                return response
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Destination updated for /{self.object.short_code}.",
        )
        return response

    def get_success_url(self):
        return reverse("shortener:list")


class LinkDeleteView(LinkOwnerRequiredMixin, DeleteView):
    """Confirm and delete a link owned by the signed-in user or guest."""

    model = ShortURL
    template_name = "shortener/link_confirm_delete.html"
    context_object_name = "link"
    http_method_names = ["get", "post"]

    def get_queryset(self):
        return self.get_owner_queryset()

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.link_owner.is_guest:
            try:
                enforce_guest_mutation_limit(self.link_owner)
            except GuestLimitError as exc:
                response = self.render_to_response(
                    self.get_context_data(object=self.object, mutation_error=exc.message)
                )
                response.status_code = 429
                if exc.retry_after:
                    response["Retry-After"] = str(exc.retry_after)
                return response
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        short_code = self.object.short_code
        response = super().form_valid(form)
        messages.success(self.request, f"Short link /{short_code} deleted.")
        return response

    def get_success_url(self):
        return reverse("shortener:list")


@require_safe
def redirect_short_url(request, short_code):
    """Redirect a short code to its validated destination URL."""
    link = get_object_or_404(ShortURL, short_code=short_code)

    try:
        validate_destination_url(link.destination_url)
    except ValidationError as exc:
        raise Http404("Short link destination is invalid.") from exc

    if request.method == "GET":
        link.record_click()

    response = HttpResponseRedirect(link.destination_url)
    response["Cache-Control"] = "no-store"
    return response
