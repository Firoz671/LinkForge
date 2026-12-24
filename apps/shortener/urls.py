"""URL configuration for the shortener application."""

from django.urls import path, re_path

from . import views
from .codes import SHORT_CODE_PATTERN

app_name = "shortener"

urlpatterns = [
    path("links/", views.LinkListView.as_view(), name="list"),
    path("links/new/", views.LinkCreateView.as_view(), name="create"),
    path("links/<int:pk>/edit/", views.LinkUpdateView.as_view(), name="edit"),
    path("links/<int:pk>/delete/", views.LinkDeleteView.as_view(), name="delete"),
    path("links/<int:pk>/analytics/", views.LinkAnalyticsView.as_view(), name="analytics"),
    re_path(
        rf"^(?P<short_code>{SHORT_CODE_PATTERN})$",
        views.redirect_short_url,
        name="redirect",
    ),
]
