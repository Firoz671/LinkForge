"""Views for the LinkForge URL shortener."""

import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_safe
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from .codes import ShortCodeGenerationError
from .forms import GuestShortURLForm, ShortURLForm
from .models import ShortURL
from .services import GuestLimitError, create_link_for_request
from .validators import validate_destination_url

logger = logging.getLogger(__name__)


class LinkListView(LoginRequiredMixin, ListView):
    """List only the signed-in user's shortened links."""

    model = ShortURL
    template_name = "shortener/link_list.html"
    context_object_name = "links"

    def get_queryset(self):
        return ShortURL.objects.filter(owner=self.request.user)


class LinkCreateView(CreateView):
    """Create a short link owned by the signed-in user or current guest."""

    model = ShortURL
    template_name = "shortener/link_form.html"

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
        if self.request.user.is_authenticated:
            return redirect("shortener:list")
        return redirect("home")


class LinkUpdateView(LoginRequiredMixin, UpdateView):
    """Edit the destination of a link owned by the signed-in user."""

    model = ShortURL
    form_class = ShortURLForm
    template_name = "shortener/link_form.html"

    def get_queryset(self):
        return ShortURL.objects.filter(owner=self.request.user)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Destination updated for /{self.object.short_code}.",
        )
        return response

    def get_success_url(self):
        return reverse("shortener:list")


class LinkDeleteView(LoginRequiredMixin, DeleteView):
    """Confirm and delete a link owned by the signed-in user."""

    model = ShortURL
    template_name = "shortener/link_confirm_delete.html"
    context_object_name = "link"
    http_method_names = ["get", "post"]

    def get_queryset(self):
        return ShortURL.objects.filter(owner=self.request.user)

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
