"""Views for the LinkForge dashboard."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from .analytics import get_dashboard_overview


class DashboardOverviewView(LoginRequiredMixin, TemplateView):
    """Show lifetime link and click totals for the signed-in user."""

    template_name = "dashboard/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(get_dashboard_overview(self.request.user))
        return context
