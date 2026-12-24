"""Analytics queries for the LinkForge dashboard."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.db.models import Count, Min, Q, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth
from django.utils import timezone
from django.utils.formats import date_format

from apps.shortener.models import Click, ShortURL

RECENT_LINKS_LIMIT = 5
RECENT_CLICKS_LIMIT = 10
TOP_LINKS_LIMIT = 5
DEFAULT_RANGE = "30d"
PRESET_RANGES = {"7d": 7, "30d": 30, "90d": 90}
ALL_TIME_RANGE = "all"
MAX_CUSTOM_RANGE_DAYS = 366
MONTHLY_THRESHOLD_DAYS = 90

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class DateRange:
    """Resolved analytics date range in the active Django timezone."""

    start_date: date
    end_date: date
    granularity: str = "day"
    selected: str = DEFAULT_RANGE
    is_custom: bool = False
    notice: str = ""

    @property
    def start_dt(self):
        """Return the inclusive start as an aware local-midnight datetime."""
        return _local_midnight(self.start_date)

    @property
    def end_dt(self):
        """Return the exclusive end as an aware local-midnight datetime."""
        return _local_midnight(self.end_date + timedelta(days=1))

    @property
    def span_days(self):
        return (self.end_date - self.start_date).days + 1


def _local_midnight(value):
    return timezone.make_aware(
        datetime.combine(value, time.min),
        timezone.get_current_timezone(),
    )


def _parse_iso_date(value):
    if not _ISO_DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _preset_range(selected, today, *, notice=""):
    days = PRESET_RANGES[selected]
    return DateRange(
        start_date=today - timedelta(days=days - 1),
        end_date=today,
        granularity="day",
        selected=selected,
        is_custom=False,
        notice=notice,
    )


def _default_range(today, notice=""):
    return _preset_range(DEFAULT_RANGE, today, notice=notice)


def _resolve_custom_range(raw_start, raw_end, today):
    if not raw_start or not raw_end:
        return (
            None,
            "Enter both a start date and an end date to use a custom range. "
            "Showing the last 30 days instead.",
        )

    start = _parse_iso_date(raw_start)
    end = _parse_iso_date(raw_end)
    if start is None or end is None:
        return (
            None,
            "Dates must use the YYYY-MM-DD format. Showing the last 30 days instead.",
        )
    if start > end:
        return (
            None,
            "The start date must be on or before the end date. Showing the last 30 days instead.",
        )
    if end > today:
        return (
            None,
            "The end date cannot be in the future. Showing the last 30 days instead.",
        )
    if (end - start).days + 1 > MAX_CUSTOM_RANGE_DAYS:
        return (
            None,
            f"Custom date ranges can span at most {MAX_CUSTOM_RANGE_DAYS} days. "
            "Showing the last 30 days instead.",
        )
    return (
        DateRange(
            start_date=start,
            end_date=end,
            granularity="day",
            selected="custom",
            is_custom=True,
        ),
        "",
    )


def resolve_date_range(query_params, *, earliest_click_provider, today=None):
    """Resolve dashboard date filters, falling back to the last 30 days.

    A valid custom range takes precedence. Invalid, partial, reversed, future,
    or excessive ranges fall back to 30 days with a user-facing notice.
    """
    today = today or timezone.localdate()
    raw_start = (query_params.get("start") or "").strip()
    raw_end = (query_params.get("end") or "").strip()

    if raw_start or raw_end:
        resolved, notice = _resolve_custom_range(raw_start, raw_end, today)
        if resolved is not None:
            return resolved
        return _default_range(today, notice)

    raw_range = (query_params.get("range") or "").strip()
    if raw_range in PRESET_RANGES:
        return _preset_range(raw_range, today)
    if raw_range == ALL_TIME_RANGE:
        earliest = earliest_click_provider()
        if earliest is None:
            return DateRange(
                start_date=today,
                end_date=today,
                granularity="day",
                selected=ALL_TIME_RANGE,
                is_custom=False,
            )
        if timezone.is_aware(earliest):
            earliest_date = timezone.localtime(earliest).date()
        else:
            earliest_date = earliest.date()
        if earliest_date > today:
            earliest_date = today
        span_days = (today - earliest_date).days + 1
        return DateRange(
            start_date=earliest_date,
            end_date=today,
            granularity="month" if span_days > MONTHLY_THRESHOLD_DAYS else "day",
            selected=ALL_TIME_RANGE,
            is_custom=False,
        )
    if raw_range:
        return _default_range(
            today,
            "Unknown date range. Showing the last 30 days instead.",
        )
    return _default_range(today)


def _period_key(value):
    if isinstance(value, datetime):
        return value.date()
    return value


def _next_month(value):
    if value.month == 12:
        return date(value.year + 1, 1, 1)
    return date(value.year, value.month + 1, 1)


def get_click_trend(clicks, date_range):
    """Aggregate clicks into zero-filled day or month buckets for ``date_range``."""
    trunc = TruncMonth if date_range.granularity == "month" else TruncDate
    tz = timezone.get_current_timezone()
    rows = (
        clicks.filter(
            clicked_at__gte=date_range.start_dt,
            clicked_at__lt=date_range.end_dt,
        )
        .annotate(period=trunc("clicked_at", tzinfo=tz))
        .values("period")
        .annotate(total=Count("id"))
        .order_by("period")
    )
    counts = {_period_key(row["period"]): row["total"] for row in rows}

    series = []
    if date_range.granularity == "month":
        cursor = date_range.start_date.replace(day=1)
        last_month = date_range.end_date.replace(day=1)
        while cursor <= last_month:
            series.append(
                {
                    "date": cursor.isoformat(),
                    "label": date_format(cursor, "M Y"),
                    "full_label": date_format(cursor, "F Y"),
                    "count": counts.get(cursor, 0),
                }
            )
            cursor = _next_month(cursor)
    else:
        cursor = date_range.start_date
        while cursor <= date_range.end_date:
            series.append(
                {
                    "date": cursor.isoformat(),
                    "label": date_format(cursor, "M j"),
                    "full_label": date_format(cursor, "M j, Y"),
                    "count": counts.get(cursor, 0),
                }
            )
            cursor += timedelta(days=1)
    return series


def _share_percent(value, total):
    if not total:
        return 0.0
    return round(value * 100 / total, 1)


def build_trend_chart(series):
    """Build the Chart.js payload for a zero-filled trend series."""
    return {
        "labels": [point["label"] for point in series],
        "values": [point["count"] for point in series],
    }


def build_distribution_chart(distribution):
    """Build the Chart.js payload for the link distribution buckets."""
    return {
        "labels": [item["label"] for item in distribution],
        "values": [item["clicks"] for item in distribution],
    }


def get_trend_summary(trend_series, period_total_clicks, granularity):
    """Return an accessible text summary of the click trend."""
    if not period_total_clicks or not trend_series:
        return ""
    peak = max(trend_series, key=lambda point: point["count"])
    bucket_count = len(trend_series)
    bucket_word = "month" if granularity == "month" else "day"
    bucket_label = f"{bucket_count} {bucket_word}{'' if bucket_count == 1 else 's'}"
    click_label = f"{period_total_clicks} click{'' if period_total_clicks == 1 else 's'}"
    peak_clicks = f"{peak['count']} click{'' if peak['count'] == 1 else 's'}"
    preposition = "in" if granularity == "month" else "on"
    return (
        f"{click_label} across {bucket_label}, peaking at {peak_clicks} "
        f"{preposition} {peak['full_label']}."
    )


def get_distribution_summary(distribution, period_total_clicks):
    """Return an accessible text summary of the click distribution."""
    if not distribution or not period_total_clicks:
        return ""
    parts = []
    for item in distribution:
        click_word = "click" if item["clicks"] == 1 else "clicks"
        parts.append(
            f"{item['label']}: {item['clicks']} {click_word} ({item['share_percent']:.1f}%)"
        )
    return "Click distribution: " + "; ".join(parts) + "."


def get_lifetime_link_totals(user):
    """Return lifetime link and click totals for ``user``'s library."""
    return ShortURL.objects.filter(owner=user).aggregate(
        total_links=Count("id"),
        total_clicks=Coalesce(Sum("click_count"), 0),
    )


def get_dashboard_overview(user):
    """Return lifetime link totals and the most recent links for ``user``."""
    links = ShortURL.objects.filter(owner=user)
    stats = get_lifetime_link_totals(user)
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


def get_analytics_overview(user, date_range):
    """Return date-filtered click analytics for ``user``."""
    links = ShortURL.objects.filter(owner=user)
    trend_series = get_click_trend(
        Click.objects.filter(short_url__owner=user),
        date_range,
    )
    period_total_clicks = sum(point["count"] for point in trend_series)

    link_rows = list(
        links.annotate(
            period_clicks=Count(
                "clicks",
                filter=Q(
                    clicks__clicked_at__gte=date_range.start_dt,
                    clicks__clicked_at__lt=date_range.end_dt,
                ),
            )
        ).order_by("-period_clicks", "created_at", "pk")
    )
    positive_links = [link for link in link_rows if link.period_clicks > 0]

    top_links = []
    for link in positive_links[:TOP_LINKS_LIMIT]:
        top_links.append(
            {
                "pk": link.pk,
                "short_code": link.short_code,
                "destination_url": link.destination_url,
                "clicks": link.period_clicks,
                "lifetime_clicks": link.click_count,
                "share_percent": _share_percent(link.period_clicks, period_total_clicks),
            }
        )

    distribution = [
        {
            "label": f"/{link['short_code']}",
            "short_code": link["short_code"],
            "clicks": link["clicks"],
            "share_percent": link["share_percent"],
            "is_other": False,
        }
        for link in top_links
    ]
    other_clicks = sum(link.period_clicks for link in positive_links[TOP_LINKS_LIMIT:])
    if other_clicks:
        distribution.append(
            {
                "label": "Other links",
                "short_code": None,
                "clicks": other_clicks,
                "share_percent": _share_percent(other_clicks, period_total_clicks),
                "is_other": True,
            }
        )

    return {
        "trend_series": trend_series,
        "period_total_clicks": period_total_clicks,
        "total_links": len(link_rows),
        "active_links_count": len(positive_links),
        "top_links": top_links,
        "distribution": distribution,
    }


def get_link_analytics(link, date_range):
    """Return date-filtered click analytics for a single link."""
    clicks = Click.objects.filter(short_url=link)
    trend_series = get_click_trend(clicks, date_range)
    period_total_clicks = sum(point["count"] for point in trend_series)
    peak = None
    if period_total_clicks:
        peak = max(trend_series, key=lambda point: point["count"])
    recent_clicks = list(
        clicks.filter(
            clicked_at__gte=date_range.start_dt,
            clicked_at__lt=date_range.end_dt,
        ).order_by("-clicked_at", "-pk")[:RECENT_CLICKS_LIMIT]
    )
    return {
        "trend_series": trend_series,
        "period_total_clicks": period_total_clicks,
        "peak": peak,
        "recent_clicks": recent_clicks,
    }


def get_date_range_context(date_range):
    """Return shared template context for a resolved analytics date range."""
    return {
        "date_range": date_range,
        "granularity_label": (
            "Monthly totals" if date_range.granularity == "month" else "Daily totals"
        ),
        "custom_start": date_range.start_date.isoformat() if date_range.is_custom else "",
        "custom_end": date_range.end_date.isoformat() if date_range.is_custom else "",
        "today_iso": timezone.localdate().isoformat(),
        "timezone_name": timezone.get_current_timezone_name(),
    }


def build_link_analytics_context(
    link,
    query_params,
    *,
    analytics_url,
    guest_analytics=False,
):
    """Build shared, owner-scoped analytics context for a single link."""
    clicks = Click.objects.filter(short_url=link)

    def get_earliest_click():
        return clicks.aggregate(earliest=Min("clicked_at"))["earliest"]

    date_range = resolve_date_range(
        query_params,
        earliest_click_provider=get_earliest_click,
    )
    analytics = get_link_analytics(link, date_range)
    context = {}
    context.update(analytics)
    context.update(get_date_range_context(date_range))
    context.update(
        {
            "link": link,
            "peak_label": "Peak month" if date_range.granularity == "month" else "Peak day",
            "trend_chart": build_trend_chart(analytics["trend_series"]),
            "trend_summary": get_trend_summary(
                analytics["trend_series"],
                analytics["period_total_clicks"],
                date_range.granularity,
            ),
            "date_filter_url": analytics_url,
            "guest_analytics": guest_analytics,
        }
    )
    return context
