"""Views for the LinkForge URL shortener."""

from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_safe

from .models import ShortURL
from .validators import validate_destination_url


@require_safe
def redirect_short_url(request, short_code):
    """Redirect a short code to its validated destination URL."""
    link = get_object_or_404(ShortURL, short_code=short_code)

    try:
        validate_destination_url(link.destination_url)
    except ValidationError as exc:
        raise Http404("Short link destination is invalid.") from exc

    response = HttpResponseRedirect(link.destination_url)
    response["Cache-Control"] = "no-store"
    return response
