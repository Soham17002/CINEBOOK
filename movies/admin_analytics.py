"""Permission-protected CINEBOOK business analytics dashboard and CSV export."""
import csv
from datetime import date, timedelta

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone

from .analytics import build_dashboard_data, iter_csv_rows


class _Echo:
    def write(self, value):
        return value


def _authorized(user):
    return user.is_superuser or user.has_perm("movies.view_business_analytics")


def _date_filter(request):
    today = timezone.localdate()
    preset = request.GET.get("range", "30d")
    if preset == "today":
        start, end = today, today
    elif preset == "7d":
        start, end = today - timedelta(days=6), today
    elif preset == "month":
        start, end = today.replace(day=1), today
    elif preset == "year":
        start, end = today.replace(month=1, day=1), today
    elif preset == "custom":
        try:
            start = date.fromisoformat(request.GET.get("start", ""))
            end = date.fromisoformat(request.GET.get("end", ""))
        except (TypeError, ValueError):
            start, end = today - timedelta(days=29), today
            return start, end, "Please enter a valid start and end date."
    else:
        start, end = today - timedelta(days=29), today
        preset = "30d"
    if start > end:
        return today - timedelta(days=29), today, "Start date must be on or before the end date."
    if (end - start).days > 3660:
        return today - timedelta(days=29), today, "Choose a date range of 10 years or less."
    return start, end, ""


@staff_member_required(login_url="admin:login")
def dashboard(request):
    if not _authorized(request.user):
        raise PermissionDenied("You do not have permission to view CINEBOOK business analytics.")
    start_date, end_date, filter_error = _date_filter(request)
    data = build_dashboard_data(start_date, end_date)
    context = {
        **data,
        "start_date": start_date,
        "end_date": end_date,
        "filter_error": filter_error,
        "selected_range": request.GET.get("range", "30d"),
        "csv_url": request.path.rstrip("/") + "/export.csv?" + request.GET.urlencode(),
    }
    return render(request, "admin/cinebook_analytics.html", context)


@staff_member_required(login_url="admin:login")
def dashboard_csv(request):
    if not _authorized(request.user):
        raise PermissionDenied("You do not have permission to export CINEBOOK analytics.")
    start_date, end_date, filter_error = _date_filter(request)
    if filter_error:
        # A malformed filter must not silently export a different report.
        from django.http import HttpResponseBadRequest
        return HttpResponseBadRequest(filter_error)
    data = build_dashboard_data(start_date, end_date)
    writer = csv.writer(_Echo())

    def rows():
        for row in iter_csv_rows(start_date, end_date, data):
            yield writer.writerow(row)

    response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="cinebook-analytics-{start_date.isoformat()}-to-{end_date.isoformat()}.csv"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
