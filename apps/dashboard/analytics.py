"""Analytics queries for the LinkForge dashboard."""

from django.db.models import Count, Sum
from django.db.models.functions import Coalesce

from apps.shortener.models import ShortURL

RECENT_LINKS_LIMIT = 5


def get_dashboard_overview(user):
    """Return lifetime link totals and the most recent links for ``user``."""
    links = ShortURL.objects.filter(owner=user)
    stats = links.aggregate(
        total_links=Count("id"),
        total_clicks=Coalesce(Sum("click_count"), 0),
    )
    total_links = stats["total_links"]
    total_clicks = stats["total_clicks"]
    average_clicks = total_clicks / total_links if total_links else 0.0
    recent_links = list(links.order_by("-created_at", "-pk")[:RECENT_LINKS_LIMIT])

    return {
        "total_links": total_links,
        "total_clicks": total_clicks,
        "average_clicks": average_clicks,
        "recent_links": recent_links,
    }
