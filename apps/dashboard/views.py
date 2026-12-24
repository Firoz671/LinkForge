"""Views for the LinkForge dashboard."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Min
from django.utils import timezone
from django.views.generic import TemplateView

from apps.shortener.models import Click

from .analytics import (
    build_distribution_chart,
    build_trend_chart,
    get_analytics_overview,
    get_dashboard_overview,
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
        context.update(
            {
                "date_range": date_range,
                "granularity_label": (
                    "Monthly totals" if date_range.granularity == "month" else "Daily totals"
                ),
                "custom_start": (date_range.start_date.isoformat() if date_range.is_custom else ""),
                "custom_end": date_range.end_date.isoformat() if date_range.is_custom else "",
                "today_iso": timezone.localdate().isoformat(),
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
