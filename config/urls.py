"""Root URL configuration for the LinkForge project."""

from django.contrib import admin
from django.urls import include, path

from apps.shortener.views import HomeView

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("admin/", admin.site.urls),
    path("", include("apps.shortener.urls")),
]
