"""URL configuration for the shortener application."""

from django.urls import re_path

from . import views
from .codes import SHORT_CODE_PATTERN

app_name = "shortener"

urlpatterns = [
    re_path(
        rf"^(?P<short_code>{SHORT_CODE_PATTERN})$",
        views.redirect_short_url,
        name="redirect",
    ),
]
