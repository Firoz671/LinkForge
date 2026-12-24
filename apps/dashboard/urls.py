"""URL configuration for the dashboard application."""

from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.DashboardOverviewView.as_view(), name="overview"),
    path("analytics/", views.AnalyticsOverviewView.as_view(), name="analytics"),
    path("links/<int:pk>/", views.LinkAnalyticsView.as_view(), name="link-detail"),
]
