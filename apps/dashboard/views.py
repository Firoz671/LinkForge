"""Views for the LinkForge dashboard."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Min
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.generic import TemplateView

from apps.shortener.models import Click, ShortURL

from .analytics import (
    build_distribution_chart,
    build_link_analytics_context,
    build_trend_chart,
    get_analytics_overview,
    get_dashboard_overview,
    get_date_range_context,
    get_distribution_summary,
    get_trend_summary,
    resolve_date_range,
)


class DashboardOverviewView(LoginRequiredMixin, TemplateView):
    """Show lifetime link and click totals for the signed-in user."""

    template_name = "dashboard/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(get_dashboard_overview(self.request.user))
        return context


class AnalyticsOverviewView(LoginRequiredMixin, TemplateView):
    """Show date-filtered analytics for the signed-in user's links."""

    template_name = "dashboard/analytics.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        def get_earliest_click():
            return Click.objects.filter(short_url__owner=user).aggregate(
                earliest=Min("clicked_at")
            )["earliest"]

        date_range = resolve_date_range(
            self.request.GET,
            earliest_click_provider=get_earliest_click,
        )
        analytics = get_analytics_overview(user, date_range)
        context.update(analytics)
        context.update(get_date_range_context(date_range))
        context.update(
            {
                "trend_chart": build_trend_chart(analytics["trend_series"]),
                "distribution_chart": build_distribution_chart(analytics["distribution"]),
                "trend_summary": get_trend_summary(
                    analytics["trend_series"],
                    analytics["period_total_clicks"],
                    date_range.granularity,
                ),
                "distribution_summary": get_distribution_summary(
                    analytics["distribution"],
                    analytics["period_total_clicks"],
                ),
            }
        )
        return context


class LinkAnalyticsView(LoginRequiredMixin, TemplateView):
    """Show date-filtered analytics for one link owned by the signed-in user."""

    template_name = "dashboard/link_analytics.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        link = get_object_or_404(
            ShortURL,
            pk=self.kwargs["pk"],
            owner=self.request.user,
        )
        context.update(
            build_link_analytics_context(
                link,
                self.request.GET,
                analytics_url=reverse("dashboard:link-detail", args=[link.pk]),
            )
        )
        return context
